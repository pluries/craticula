from __future__ import annotations

import json
import math
from typing import Any, NoReturn, TypeAlias

JsonValue: TypeAlias = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]

MAX_LENGTH = 4_194_304


class JsonError(Exception):
    """A text the strict reader refuses."""


def _constant(name: str) -> NoReturn:
    raise JsonError(f"the constant {name} is not JSON")


def _number(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise JsonError(f"the number {text[:32]} is out of range")
    return value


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
    try:
        value: JsonValue = json.loads(text, object_pairs_hook=_object, parse_constant=_constant, parse_float=_number)
    except RecursionError as error:
        raise JsonError("the document is nested too deeply") from error
    except ValueError as error:
        raise JsonError(str(error)) from error
    return value


def write_json(value: object) -> str:
    """One compact line: no spaces, non-ASCII kept as UTF-8, integers as digits."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
