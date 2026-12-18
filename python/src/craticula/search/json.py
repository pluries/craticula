from __future__ import annotations

from typing import Any

from ..errors import INVALID_REQUEST, CompileError
from ..ir import TypedValueIr
from ..jsonio import JsonFloat
from ..schema import Field
from ..sql.values import normalize_instant


def format_for(field_type: str) -> str | None:
    """The explicit `format` a range query on a date-typed field carries (OSE-8)."""
    if field_type == "date":
        return "strict_date"
    return "strict_date_optional_time" if field_type == "datetime" else None


def _json_number(text: str, field_name: str) -> JsonFloat:
    """A decimal's text as a JSON number literal. The IR's decimal pattern allows leading zeros, which JSON does not, and the body must stay valid JSON."""
    integer, _, fraction = text.removeprefix("-").partition(".")
    leading_zero = len(integer) > 1 and integer.startswith("0")
    if integer == "" or leading_zero or (text.endswith(".") and fraction == ""):
        raise CompileError(INVALID_REQUEST, f"The decimal value on field '{field_name[:64]}' is not a JSON number literal (a leading zero is not valid JSON).")
    return JsonFloat(text)


def encode_search(value: TypedValueIr, field: Field, field_name: str) -> Any:
    """A typed IR value as a JSON value of a search query; a decimal is a JSON number with the digits it was written with."""
    if value["type"] == "null":
        return None
    if value["type"] != field.type:
        raise CompileError(
            INVALID_REQUEST,
            f"A '{value['type']}' value cannot be embedded against field '{field_name[:64]}', declared '{field.type}': the coercion stage runs before a compiler.",
        )
    if value["type"] == "decimal":
        return _json_number(str(value["value"]), field_name)
    if value["type"] == "datetime":
        return normalize_instant(value["value"], True, "none")
    if value["type"] == "int64":
        return int(value["value"])
    return value["value"]
