from __future__ import annotations

import re

from ..ir import ComparisonIr, FilterNodeIr, TypedValueIr
from .values import Obj, is_record, malformed, number_text

#: Reads a host- or client-supplied filter node (`ir.schema.json` `filterNode`): the `customFilters` extension. The shape is checked
#: exactly as the schema states it; anything else is refused as a malformed request. Limits and the allowlist are separate stages.
UNARY = ("blank", "notBlank", "true", "false")
BINARY = ("eq", "neq", "gt", "gte", "lt", "lte", "contains", "notContains", "startsWith", "endsWith")
SET = ("in", "notIn")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})", re.ASCII)
_DECIMAL = re.compile(r"-?\d+(\.\d+)?", re.ASCII)
_WHOLE = re.compile(r"-?\d+", re.ASCII)
_ZONE_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_+-")
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1


def zone_shaped(zone: str) -> bool:
    """An IANA-looking zone id: segments of letters, digits, `_`, `+` and `-`, joined by `/`."""
    segments = zone.split("/")
    return all(segment != "" and all(character in _ZONE_CHARACTERS for character in segment) for segment in segments)


def _exactly(source: Obj, allowed: tuple[str, ...], where: str) -> None:
    for key in source:
        if key not in allowed:
            raise malformed(f"{where} has an unknown member '{key}'.")


def _field_name(source: Obj, where: str) -> str:
    field = source.get("field")
    if not isinstance(field, str) or not 0 < len(field) <= 256:
        raise malformed(f"{where} needs a 'field' of 1 to 256 characters.")
    return field


def _int64(raw: object, where: str) -> TypedValueIr:
    text = number_text(raw)
    if text is None or _WHOLE.fullmatch(text) is None:
        raise malformed(f"{where}: an int64 value must be a whole number.")
    big = int(text)
    if not INT64_MIN <= big <= INT64_MAX:
        raise malformed(f"{where}: an int64 value must fit 64 bits.")
    return {"type": "int64", "value": big if abs(big) <= 9_007_199_254_740_991 else text}


def _datetime(value: Obj, raw: object, where: str) -> TypedValueIr:
    _exactly(value, ("type", "value", "zone"), where)
    zone = value.get("zone")
    if not isinstance(raw, str) or _DATETIME.fullmatch(raw) is None:
        raise malformed(f"{where}: a datetime value must be an ISO-8601 instant.")
    if not isinstance(zone, str) or not 0 < len(zone) <= 64 or not zone_shaped(zone):
        raise malformed(f"{where}: a datetime value needs a time zone id.")
    return {"type": "datetime", "value": raw, "zone": zone}


def read_typed_value(value: object, where: str) -> TypedValueIr:
    if not is_record(value):
        raise malformed(f"{where} must be a typed value object.")
    kind = value.get("type")
    raw = value.get("value")
    if kind == "null":
        _exactly(value, ("type",), where)
        return {"type": "null"}
    if kind == "datetime":
        return _datetime(value, raw, where)
    if kind not in ("string", "int64", "decimal", "double", "boolean", "date"):
        raise malformed(f"{where} has an unknown value type.")
    _exactly(value, ("type", "value"), where)
    if kind == "string":
        if not isinstance(raw, str) or len(raw) > 8192:
            raise malformed(f"{where}: a string value must be text of at most 8192 characters.")
        return {"type": "string", "value": raw}
    if kind == "int64":
        return _int64(raw, where)
    if kind == "decimal":
        if not isinstance(raw, str) or len(raw) > 128 or _DECIMAL.fullmatch(raw) is None:
            raise malformed(f'{where}: a decimal value must be text such as "19.99", at most 128 characters.')
        return {"type": "decimal", "value": raw}
    if kind == "double":
        text = number_text(raw)
        if text is None:
            raise malformed(f"{where}: a double value must be a number.")
        return {"type": "double", "value": float(text)}
    if kind == "boolean":
        if not isinstance(raw, bool):
            raise malformed(f"{where}: a boolean value must be true or false.")
        return {"type": "boolean", "value": raw}
    if not isinstance(raw, str) or _DATE.fullmatch(raw) is None:
        raise malformed(f"{where}: a date value must be YYYY-MM-DD.")
    return {"type": "date", "value": raw}


def _read_comparison(source: Obj, where: str) -> ComparisonIr:
    op = source.get("op")
    if not isinstance(op, str):
        raise malformed(f"{where} needs an 'op'.")
    field = _field_name(source, where)
    if op in UNARY:
        _exactly(source, ("type", "field", "op"), where)
        return {"type": "comparison", "field": field, "op": op}
    if op in BINARY:
        _exactly(source, ("type", "field", "op", "value"), where)
        return {"type": "comparison", "field": field, "op": op, "value": read_typed_value(source.get("value"), f"{where}.value")}
    if op in SET:
        _exactly(source, ("type", "field", "op", "values"), where)
        values = source.get("values")
        if not isinstance(values, list):
            raise malformed(f"{where}.values must be an array.")
        return {"type": "comparison", "field": field, "op": op, "values": [read_typed_value(v, f"{where}.values[{i}]") for i, v in enumerate(values)]}
    if op == "inRange":
        _exactly(source, ("type", "field", "op", "from", "to", "fromInclusive", "toInclusive"), where)
        if not isinstance(source.get("fromInclusive"), bool) or not isinstance(source.get("toInclusive"), bool):
            raise malformed(f"{where} needs fromInclusive and toInclusive.")
        return {
            "type": "comparison",
            "field": field,
            "op": op,
            "from": read_typed_value(source.get("from"), f"{where}.from"),
            "to": read_typed_value(source.get("to"), f"{where}.to"),
            "fromInclusive": source["fromInclusive"],
            "toInclusive": source["toInclusive"],
        }
    raise malformed(f"{where} has an operator outside the closed set.")


def read_filter_node(value: object, where: str = "customFilters") -> FilterNodeIr:
    if not is_record(value):
        raise malformed(f"{where} must be a filter node object.")
    kind = value.get("type")
    if kind == "and" or kind == "or":
        _exactly(value, ("type", "nodes"), where)
        nodes = value.get("nodes")
        if not isinstance(nodes, list) or len(nodes) == 0:
            raise malformed(f"{where}.nodes must be a non-empty array.")
        return {"type": kind, "nodes": [read_filter_node(n, f"{where}.nodes[{i}]") for i, n in enumerate(nodes)]}
    if kind == "not":
        _exactly(value, ("type", "node"), where)
        return {"type": "not", "node": read_filter_node(value.get("node"), f"{where}.node")}
    if kind == "comparison":
        return _read_comparison(value, where)
    raise malformed(f"{where} has an unknown node type.")


__all__ = ["read_filter_node", "read_typed_value", "zone_shaped"]
