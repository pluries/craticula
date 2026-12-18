from __future__ import annotations

import json
import math
from decimal import Decimal
from typing import Any, NoReturn, TypeAlias


MAX_LENGTH = 4_194_304
#: The deepest nesting accepted, the C# parser's own bound.
MAX_DEPTH = 64


class JsonError(Exception):
    """A text the strict reader refuses."""


def _constant(name: str) -> NoReturn:
    raise JsonError(f"the constant {name} is not JSON")


class NegativeZero(int):
    """The integer `-0` of a JSON document: it is zero everywhere an integer is read, and keeps its sign for a column declared double (`-0` is a valid double)."""

    __slots__ = ()


def _read_int(text: str) -> int:
    return NegativeZero(0) if text == "-0" else int(text)


class JsonFloat:
    """A number written with a fraction or an exponent. It keeps its text, so `1.0` is not rewritten and a decimal is not held as a float."""

    __slots__ = ("text", "value")

    def __init__(self, text: str) -> None:
        value = float(text)
        if not math.isfinite(value):
            raise JsonError(f"the number {text[:32]} is out of range")
        self.text = text
        self.value = value

    def __repr__(self) -> str:
        return f"JsonFloat({self.text!r})"


JsonValue: TypeAlias = None | bool | int | JsonFloat | float | str | list["JsonValue"] | dict[str, "JsonValue"]


def _check_depth(text: str) -> None:
    """Refuses a document nested deeper than MAX_DEPTH before the standard reader recurses into it."""
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise JsonError(f"the document is nested deeper than {MAX_DEPTH} levels")
        elif character in "]}":
            depth -= 1


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JsonError(f"the key {json.dumps(key)[:64]} appears twice in one object")
        result[key] = value
    return result


def read_json(text: str) -> JsonValue:
    """Strict JSON: no duplicate keys, no NaN or Infinity, no number out of range. Key order and integer text are kept as written."""
    if len(text) > MAX_LENGTH:
        raise JsonError(f"the document is longer than {MAX_LENGTH} characters")
    _check_depth(text)
    try:
        value: JsonValue = json.loads(text, object_pairs_hook=_object, parse_constant=_constant, parse_float=JsonFloat, parse_int=_read_int)
    except RecursionError as error:
        raise JsonError("the document is nested too deeply") from error
    except ValueError as error:
        raise JsonError(str(error)) from error
    return value


def format_double(value: float) -> str:
    """A double as .NET writes it, because the runner compares numbers by their text: shortest round-trip digits, fixed notation from 1E-4 up to
    1E+17 (exclusive), otherwise scientific with an upper-case `E`, a sign and at least two exponent digits (`1E+19`, `1E-05`); `-0` stays `-0`."""
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("A JSON number must be finite.")
    if value == 0:
        return "-0" if math.copysign(1.0, value) < 0 else "0"
    sign, digit_tuple, exponent = Decimal(repr(value)).as_tuple()
    digits = "".join(str(digit) for digit in digit_tuple).rstrip("0") or "0"
    scientific = len("".join(str(digit) for digit in digit_tuple)) - 1 + int(exponent)
    prefix = "-" if sign else ""
    if -4 <= scientific < 17:
        if scientific >= 0:
            whole = digits[: scientific + 1].ljust(scientific + 1, "0")
            fraction = digits[scientific + 1 :]
            return f"{prefix}{whole}.{fraction}" if fraction else f"{prefix}{whole}"
        return f"{prefix}0.{'0' * (-scientific - 1)}{digits}"
    mantissa = digits[0] + ("." + digits[1:] if len(digits) > 1 else "")
    return f"{prefix}{mantissa}E{'-' if scientific < 0 else '+'}{abs(scientific):02d}"


def write_json(value: object) -> str:
    """One compact line: no spaces, non-ASCII kept as UTF-8, integers as digits, doubles as .NET writes them, a `JsonFloat` as it was read."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, JsonFloat):
        return value.text
    if isinstance(value, float):
        return format_double(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(write_json(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(str(key), ensure_ascii=False)}:{write_json(item)}" for key, item in value.items()) + "}"
    raise TypeError(f"Cannot write {type(value).__name__} as JSON.")
