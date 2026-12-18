from __future__ import annotations

from typing import Any

from ..errors import INVALID_REQUEST, CompileError
from ..ir import TypedValueIr
from ..schema import Field
from ..sql.values import normalize_instant


def encode_ejson(value: TypedValueIr, field: Field, field_name: str) -> Any:
    """A typed IR value as a MongoDB extended-JSON value: a decimal and a datetime are wrapped, the rest is data."""
    if value["type"] == "null":
        return None
    if value["type"] != field.type:
        raise CompileError(
            INVALID_REQUEST,
            f"A '{value['type']}' value cannot be embedded against field '{field_name[:64]}', declared '{field.type}': the coercion stage runs before a compiler.",
        )
    if value["type"] == "decimal":
        return {"$numberDecimal": value["value"]}
    if value["type"] == "datetime":
        return {"$date": normalize_instant(value["value"], False, "none")}
    if value["type"] == "int64":
        return int(value["value"])
    return value["value"]
