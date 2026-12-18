from __future__ import annotations

import math
import re
from typing import Any, TypeGuard

from ..errors import INVALID_REQUEST, REQUEST_PARSING, UNSUPPORTED, CompileError
from ..jsonio import JsonFloat

Obj = dict[str, Any]

MAX_SAFE_INTEGER = 9_007_199_254_740_991
_WHOLE = re.compile(r"-?\d+", re.ASCII)


def is_record(value: object) -> TypeGuard[Obj]:
    return isinstance(value, dict)


def malformed(message: str) -> CompileError:
    return CompileError(INVALID_REQUEST, message, REQUEST_PARSING, "malformed-request")


def unknown_operator(message: str) -> CompileError:
    return CompileError(INVALID_REQUEST, message, REQUEST_PARSING, "unknown-operator")


def unsupported(message: str) -> CompileError:
    return CompileError(UNSUPPORTED, f"{message} The Python request parser does not read it yet.")


def number_text(value: object) -> str | None:
    """The text of a number as written, or None for anything else. A boolean is not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, JsonFloat):
        return value.text
    if isinstance(value, float) and math.isfinite(value):
        return repr(value)
    return None


def whole_number(value: object) -> int | None:
    """A whole number within the safe range from a JSON integer, or None. `1.0` and `1e1` are not whole numbers: their text would change."""
    text = number_text(value)
    if text is None or _WHOLE.fullmatch(text) is None:
        return None
    parsed = int(text)
    return parsed if abs(parsed) <= MAX_SAFE_INTEGER else None


def required_string(source: Obj, name: str, where: str) -> str:
    value = source.get(name)
    if not isinstance(value, str):
        raise malformed(f"{where}: expected a string '{name}' property.")
    return value
