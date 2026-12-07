from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from ..agrid.dates import parse_iso_instant
from ..errors import INVALID_REQUEST, CompileError
from ..ir import TypedValueIr
from ..schema import Field
from .dialect import Param

#: Which way a datetime bound is rounded on an engine that stores milliseconds: toward the side that keeps the rows the exact bound keeps.
Rounding = Literal["none", "floor", "ceiling"]

_TICKS_PER_SECOND = 10_000_000
_TICKS_PER_MILLISECOND = 10_000
_EPOCH = datetime(1970, 1, 1)
_EPOCH_ORDINAL_DAYS = 719_163  # date(1970, 1, 1).toordinal()
_YEAR_10000_SECONDS = 253_402_300_800
_MAX_SAFE_DOUBLE = 2.0**53


def normalize_instant(value: str, fixed_width: bool, rounding: Rounding) -> str:
    """An ISO-8601 instant as UTC text: no fraction when it is whole seconds, else the fraction without trailing zeros (up to 100 ns); `fixed_width` prints milliseconds."""
    instant = parse_iso_instant(value)
    if instant is None:
        raise CompileError(INVALID_REQUEST, f"The datetime value '{value[:64]}' is not an ISO-8601 instant.")
    days = datetime(instant.year, instant.month, instant.day).toordinal() - _EPOCH_ORDINAL_DAYS
    seconds = days * 86_400 + instant.hour * 3600 + instant.minute * 60 + instant.second - instant.offset_minutes * 60
    # .NET reads up to 7 fraction digits as ticks and rounds a longer fraction half up, which can carry into the next second.
    round_up = 1 if len(instant.fraction) > 7 and int(instant.fraction[7]) >= 5 else 0
    ticks = seconds * _TICKS_PER_SECOND + int(instant.fraction[:7].ljust(7, "0")) + round_up

    sub_millisecond = ticks % _TICKS_PER_MILLISECOND
    if fixed_width and rounding != "none" and sub_millisecond != 0:
        floor = ticks - sub_millisecond
        ticks = floor if rounding == "floor" else floor + _TICKS_PER_MILLISECOND

    whole_seconds = ticks // _TICKS_PER_SECOND
    if whole_seconds >= _YEAR_10000_SECONDS:
        raise CompileError(INVALID_REQUEST, f"The datetime value '{value[:64]}' rounds past the last representable instant.")
    try:
        stamp = (_EPOCH + timedelta(seconds=whole_seconds)).strftime("%Y-%m-%dT%H:%M:%S")
    except OverflowError as error:
        raise CompileError(INVALID_REQUEST, f"The datetime value '{value[:64]}' is before the first representable instant.") from error
    fraction_ticks = ticks - whole_seconds * _TICKS_PER_SECOND
    if fixed_width and fraction_ticks % _TICKS_PER_MILLISECOND == 0:
        return f"{stamp}.{fraction_ticks // _TICKS_PER_MILLISECOND:03d}Z"
    if fraction_ticks == 0:
        return f"{stamp}Z"
    return f"{stamp}.{str(fraction_ticks).rjust(7, '0').rstrip('0')}Z"


def _mismatch(value: TypedValueIr, field: Field) -> CompileError:
    return CompileError(
        INVALID_REQUEST,
        f"A '{value['type']}' value cannot be bound against a field declared '{field.type}': the coercion stage runs before a compiler.",
    )


def encode_value(value: TypedValueIr, field: Field, fixed_width_datetimes: bool, rounding: Rounding = "none") -> Param:
    """A typed IR value as the value a driver binds. The type must be the field's own, or null."""
    if value["type"] == "null":
        return None
    if value["type"] != field.type:
        raise _mismatch(value, field)
    if value["type"] == "int64":
        return int(value["value"])
    if value["type"] == "datetime":
        return normalize_instant(value["value"], fixed_width_datetimes, rounding)
    if value["type"] == "double":
        number = value["value"]
        # JSON has one number type: a whole double is written without a fraction (`100`, not `100.0`), as the other ports write it.
        return int(number) if isinstance(number, float) and number.is_integer() and abs(number) < _MAX_SAFE_DOUBLE else number
    return value["value"]
