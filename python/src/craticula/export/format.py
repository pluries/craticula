from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..agrid.dates import parse_iso_instant, valid_calendar
from ..jsonio import format_double
from .options import CsvColumn, CsvOptions, CsvWriterError
from .pattern import DateParts, format_date_pattern, parse_date_pattern

Cell = Any
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1


@dataclass(frozen=True)
class Formatted:
    text: str
    #: EXP-6: a cell the writer formatted from a number, date, date-time or boolean is never prefixed.
    machine: bool


def _refuse(column: CsvColumn, expected: str) -> CsvWriterError:
    return CsvWriterError(f"The cell of column '{column.col_id[:64]}' is not {expected}, which the column's declared type '{column.type}' needs.")


def _is_digits(text: str) -> bool:
    return len(text) > 0 and all("0" <= c <= "9" for c in text)


def canonical_decimal(text: str) -> str | None:
    """A decimal's text as .NET prints it after parsing: leading zeros dropped, the scale kept, and a zero loses its sign."""
    negative = text.startswith("-")
    integer, point, fraction = (text[1:] if negative else text).partition(".")
    if not _is_digits(integer) or (point != "" and not _is_digits(fraction)):
        return None
    whole = integer.lstrip("0") or "0"
    all_zero = all(c == "0" for c in whole + fraction)
    sign = "-" if negative and not all_zero else ""
    return sign + whole + (point + fraction if point else "")


def _date_parts_of(text: str) -> DateParts | None:
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    year, month, day = text[0:4], text[5:7], text[8:10]
    if not (_is_digits(year) and _is_digits(month) and _is_digits(day)):
        return None
    if int(year) < 1 or not valid_calendar(int(year), int(month), int(day)):
        return None
    return DateParts(int(year), int(month), int(day), 0, 0, 0, "")


def _offset_text(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    absolute = abs(minutes)
    return f"{sign}{str(absolute // 60).rjust(2, '0')}:{str(absolute % 60).rjust(2, '0')}"


def _format_date(value: Cell, column: CsvColumn) -> str:
    if not isinstance(value, str):
        raise _refuse(column, "an ISO date text")
    parts = _date_parts_of(value)
    if parts is None:
        raise _refuse(column, "a valid yyyy-MM-dd date")
    pattern = column.format.date_pattern if column.format is not None else None
    return value if pattern is None else format_date_pattern(parse_date_pattern(pattern), parts)


def _format_datetime(value: Cell, column: CsvColumn) -> str:
    instant = parse_iso_instant(value) if isinstance(value, str) else None
    if instant is None or instant.year < 1 or len(instant.fraction) > 7:
        raise _refuse(column, "an ISO-8601 date-time with an offset, a year from 1 and at most seven fraction digits")
    parts = DateParts(instant.year, instant.month, instant.day, instant.hour, instant.minute, instant.second, instant.fraction)
    pattern = column.format.date_pattern if column.format is not None else None
    if pattern is not None:
        return format_date_pattern(parse_date_pattern(pattern), parts)
    trimmed = format_date_pattern(parse_date_pattern("FFFFFFF"), parts)
    point = "" if trimmed == "" else "." + trimmed
    day = f"{instant.year:04d}-{instant.month:02d}-{instant.day:02d}"
    time = f"{instant.hour:02d}:{instant.minute:02d}:{instant.second:02d}"
    return f"{day}T{time}{point}{_offset_text(instant.offset_minutes)}"


def _with_separator(text: str, column: CsvColumn, options: CsvOptions) -> str:
    separator = column.format.decimal_separator if column.format is not None and column.format.decimal_separator is not None else options.decimal_separator
    return text if separator == "." else text.replace(".", separator)


def _format_int64(value: Cell, column: CsvColumn) -> str:
    if isinstance(value, bool):
        raise _refuse(column, "a whole number within the 64-bit range")
    if isinstance(value, int):
        whole = value
    elif isinstance(value, str) and len(value) <= 20 and _is_digits(value.removeprefix("-")):
        whole = int(value)
    else:
        raise _refuse(column, "a whole number within the 64-bit range")
    if not _INT64_MIN <= whole <= _INT64_MAX:
        raise _refuse(column, "a whole number within the 64-bit range")
    return str(whole)


def _format_decimal(value: Cell, column: CsvColumn) -> str:
    canonical = canonical_decimal(value) if isinstance(value, str) else None
    if canonical is None:
        raise _refuse(column, "a decimal text")
    return canonical


def _format_double(value: Cell, column: CsvColumn) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _refuse(column, "a finite number")
    try:
        number = float(value)
    except OverflowError as error:
        raise _refuse(column, "a finite number") from error
    if number != number or number in (float("inf"), float("-inf")):
        raise _refuse(column, "a finite number")
    return format_double(number)


def _format_boolean(value: Cell, column: CsvColumn) -> str:
    if not isinstance(value, bool):
        raise _refuse(column, "true or false")
    return "true" if value else "false"


def format_cell(value: Cell, column: CsvColumn, options: CsvOptions) -> Formatted:
    """EXP-5: a cell as invariant text, by the column's declared type, and whether it is machine-formatted."""
    if value is None:
        return Formatted("", False)
    kind = column.type
    if kind == "string":
        if not isinstance(value, str):
            raise _refuse(column, "text")
        return Formatted(value, False)
    if kind == "int64":
        return Formatted(_format_int64(value, column), True)
    if kind == "double":
        return Formatted(_with_separator(_format_double(value, column), column, options), True)
    if kind == "boolean":
        return Formatted(_format_boolean(value, column), True)
    if kind == "decimal":
        return Formatted(_with_separator(_format_decimal(value, column), column, options), True)
    if kind == "date":
        return Formatted(_format_date(value, column), True)
    return Formatted(_format_datetime(value, column), True)
