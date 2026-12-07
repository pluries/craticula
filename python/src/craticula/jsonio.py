from __future__ import annotations

import json
import math
from typing import Any, NoReturn, TypeAlias


MAX_LENGTH = 4_194_304
#: The deepest nesting accepted, the C# parser's own bound.
MAX_DEPTH = 64


class JsonError(Exception):
    """A text the strict reader refuses."""


def _constant(name: str) -> NoReturn:
    raise JsonError(f"the constant {name} is not JSON")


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
        value: JsonValue = json.loads(text, object_pairs_hook=_object, parse_constant=_constant, parse_float=JsonFloat)
    except RecursionError as error:
        raise JsonError("the document is nested too deeply") from error
    except ValueError as error:
        raise JsonError(str(error)) from error
    return value


def write_json(value: object) -> str:
    """One compact line: no spaces, non-ASCII kept as UTF-8, integers as digits."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
