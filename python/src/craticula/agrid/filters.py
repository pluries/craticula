from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ..errors import INVALID_REQUEST, TYPE_COERCION, CompileError
from ..ir import FilterNodeIr, TypedValueIr
from ..schema import GridSchema
from .dates import is_iso_instant, local_date_time_to_instant, parse_wire_date, resolve_preset
from .values import Obj, is_record, malformed, number_text, required_string, unknown_operator

MAX_VALUE_LENGTH = 8192
MAX_ID_LENGTH = 256


@dataclass(frozen=True)
class DateContext:
    """What date resolution needs from the request and the host: the zone (never the machine's), a clock read only for a preset, the week start."""

    zone: str
    now: Callable[[], datetime]
    first_day_of_week: int


_TEXT = {"equals": "eq", "notEqual": "neq", "contains": "contains", "notContains": "notContains", "startsWith": "startsWith", "endsWith": "endsWith", "blank": "blank", "notBlank": "notBlank"}
_NUMBER = {"equals": "eq", "notEqual": "neq", "lessThan": "lt", "lessThanOrEqual": "lte", "greaterThan": "gt", "greaterThanOrEqual": "gte", "blank": "blank", "notBlank": "notBlank"}
_DATE_OPS = dict(_NUMBER)
_IN_RANGE_MESSAGE = "native 'inRange' carries no boundary-inclusivity flags; use the 'customFilters' extension instead."


def _combine(nodes: list[FilterNodeIr], is_and: bool, where: str) -> FilterNodeIr:
    if not nodes:
        raise malformed(f"{where}: a combined filter has no conditions.")
    if len(nodes) == 1:
        return nodes[0]
    return {"type": "and" if is_and else "or", "nodes": nodes}


def _text_condition(field: str, condition: Obj) -> FilterNodeIr:
    kind = required_string(condition, "type", field)
    op = _TEXT.get(kind)
    if op is None:
        raise unknown_operator(f"Column '{field}': 'text' filterType does not recognize condition type '{kind[:64]}'.")
    if op in ("blank", "notBlank"):
        return {"type": "comparison", "field": field, "op": op}
    value = condition.get("filter")
    if not isinstance(value, str) or len(value) > MAX_VALUE_LENGTH:
        raise malformed(f"Column '{field}' ('text' filter): expected a string 'filter' value of at most {MAX_VALUE_LENGTH} characters.")
    return {"type": "comparison", "field": field, "op": op, "value": {"type": "string", "value": value}}


def _number_condition(field: str, condition: Obj) -> FilterNodeIr:
    kind = required_string(condition, "type", field)
    if kind == "inRange":
        raise unknown_operator(f"Column '{field}': {_IN_RANGE_MESSAGE}")
    op = _NUMBER.get(kind)
    if op is None:
        raise unknown_operator(f"Column '{field}': 'number' filterType does not recognize condition type '{kind[:64]}'.")
    if op in ("blank", "notBlank"):
        return {"type": "comparison", "field": field, "op": op}
    value = condition.get("filter")
    text = value if isinstance(value, str) else number_text(value)
    if text is None or len(text) > MAX_VALUE_LENGTH:
        raise malformed(f"Column '{field}' ('number' filter): expected a numeric or string 'filter' value of at most {MAX_VALUE_LENGTH} characters.")
    return {"type": "comparison", "field": field, "op": op, "value": {"type": "string", "value": text}}


def _wire_date_value(field: str, prop: str, raw: str, schema: GridSchema, ctx: DateContext) -> TypedValueIr:
    """AG Grid's wire date text as the typed value the field's declared type calls for (SEM-4)."""
    declared = schema.fields.get(field)
    kind = None if declared is None else declared.type
    if kind != "date" and kind != "datetime":
        return {"type": "string", "value": raw}
    parsed = parse_wire_date(raw)
    if parsed is None:
        raise CompileError(
            INVALID_REQUEST,
            f"Column '{field}': '{prop}' value '{raw[:64]}' is not one of AG Grid's date-filter wire formats ('YYYY-MM-DD' or 'YYYY-MM-DD hh:mm:ss').",
            TYPE_COERCION,
            "uncoercible-value",
        )
    day, clock = parsed
    if kind == "datetime":
        return {"type": "datetime", "value": local_date_time_to_instant(f"{day} {clock or '00:00:00'}", ctx.zone), "zone": ctx.zone}
    if clock is not None and clock != "00:00:00":
        raise malformed(f"Column '{field}' is declared 'date', but '{prop}' carries a non-midnight time ('{raw[:64]}'); declare the field 'datetime' if the time matters.")
    return {"type": "date", "value": day}


def _preset_node(field: str, name: str, schema: GridSchema, ctx: DateContext) -> FilterNodeIr | None:
    resolved = resolve_preset(name, ctx.now(), ctx.zone, ctx.first_day_of_week)
    if resolved is None:
        return None
    declared = schema.fields.get(field)
    kind = None if declared is None else declared.type
    if kind != "date" and kind != "datetime":
        raise malformed(f"Column '{field}': the date preset '{name}' targets a field that is not declared as a date or datetime in the schema.")

    def bound(day: str) -> TypedValueIr:
        if kind == "date":
            return {"type": "date", "value": day}
        return {"type": "datetime", "value": local_date_time_to_instant(f"{day} 00:00:00", ctx.zone), "zone": ctx.zone}

    return {"type": "comparison", "field": field, "op": "inRange", "from": bound(resolved[0]), "to": bound(resolved[1]), "fromInclusive": True, "toInclusive": False}


def _date_condition(field: str, condition: Obj, schema: GridSchema, ctx: DateContext) -> FilterNodeIr:
    kind = required_string(condition, "type", field)
    if kind == "inRange":
        raise unknown_operator(f"Column '{field}': {_IN_RANGE_MESSAGE}")
    preset = _preset_node(field, kind, schema, ctx)
    if preset is not None:
        return preset
    op = _DATE_OPS.get(kind)
    if op is None:
        raise unknown_operator(f"Column '{field}': 'date' filterType does not recognize condition type '{kind[:64]}'.")
    if op in ("blank", "notBlank"):
        return {"type": "comparison", "field": field, "op": op}
    raw = condition.get("dateFrom")
    if not isinstance(raw, str) or len(raw) > MAX_VALUE_LENGTH:
        raise malformed(f"Column '{field}' ('date' filter): expected a string 'dateFrom' value of at most {MAX_VALUE_LENGTH} characters.")
    return {"type": "comparison", "field": field, "op": op, "value": _wire_date_value(field, "dateFrom", raw, schema, ctx)}


def _set_condition(field: str, condition: Obj, schema: GridSchema, ctx: DateContext) -> FilterNodeIr:
    values = condition.get("values")
    if values is None:
        raise malformed(f"Column '{field}': a 'set' filter requires a non-null 'values' array.")
    if not isinstance(values, list):
        raise malformed(f"Column '{field}': a 'set' filter's 'values' must be an array.")
    declared = schema.fields.get(field)
    declared_type = None if declared is None else declared.type
    typed: list[TypedValueIr] = []
    for element in values:
        if not isinstance(element, str) or len(element) > MAX_VALUE_LENGTH:
            raise malformed(f"Column '{field}': a 'set' filter's 'values' entry must be a string of at most {MAX_VALUE_LENGTH} characters.")
        if declared_type == "datetime" and is_iso_instant(element):
            typed.append({"type": "string", "value": element})
        else:
            typed.append(_wire_date_value(field, "values", element, schema, ctx))
    if len(typed) == 1 and declared_type == "boolean" and typed[0]["value"] in ("true", "false"):
        return {"type": "comparison", "field": field, "op": typed[0]["value"]}
    return {"type": "comparison", "field": field, "op": "in", "values": typed}


def _single_condition(field: str, condition: object, schema: GridSchema, ctx: DateContext) -> FilterNodeIr:
    if not is_record(condition):
        raise malformed(f"Column '{field}': a condition must be an object.")
    filter_type = required_string(condition, "filterType", field)
    if filter_type == "text":
        return _text_condition(field, condition)
    if filter_type == "number":
        return _number_condition(field, condition)
    if filter_type == "set":
        return _set_condition(field, condition, schema, ctx)
    if filter_type == "date":
        return _date_condition(field, condition, schema, ctx)
    raise unknown_operator(f"Column '{field}': unrecognized filterType '{filter_type[:64]}'.")


def _combine_by_operator(field: str, entry: Obj, nodes: list[FilterNodeIr]) -> FilterNodeIr:
    operator = required_string(entry, "operator", field)
    if operator != "AND" and operator != "OR":
        raise malformed(f"Column '{field}': combined filter has an unrecognized 'operator' value '{operator[:64]}' (expected 'AND' or 'OR').")
    return _combine(nodes, operator == "AND", field)


def _condition_or_combined(field: str, entry: Obj, schema: GridSchema, ctx: DateContext) -> FilterNodeIr:
    if "conditions" in entry:
        conditions = entry["conditions"]
        if not isinstance(conditions, list):
            raise malformed(f"Column '{field}': 'conditions' must be an array.")
        return _combine_by_operator(field, entry, [_single_condition(field, c, schema, ctx) for c in conditions])
    if "condition1" in entry:
        if "condition2" not in entry:
            raise malformed(f"Column '{field}': legacy combined form has 'condition1' but is missing 'condition2'.")
        return _combine_by_operator(field, entry, [_single_condition(field, entry["condition1"], schema, ctx), _single_condition(field, entry["condition2"], schema, ctx)])
    return _single_condition(field, entry, schema, ctx)


def _column_entry(field: str, entry: Obj, schema: GridSchema, ctx: DateContext) -> FilterNodeIr | None:
    if required_string(entry, "filterType", field) != "multi":
        return _condition_or_combined(field, entry, schema, ctx)
    models = entry.get("filterModels")
    if not isinstance(models, list):
        raise malformed(f"Column '{field}': 'multi' filterType requires a 'filterModels' array.")
    nodes: list[FilterNodeIr] = []
    for model in models:
        if model is None:
            continue
        if not is_record(model):
            raise malformed(f"Column '{field}': a 'multi' filterModels entry must be an object or null.")
        nodes.append(_condition_or_combined(field, model, schema, ctx))
    return _combine(nodes, True, field) if nodes else None


def parse_filter_model(root: Obj, schema: GridSchema, ctx: DateContext) -> FilterNodeIr | None:
    """The AG Grid `filterModel` as a filter tree: one node per column, ANDed in the order of the model."""
    model = root.get("filterModel")
    if model is None:
        return None
    if not is_record(model):
        raise malformed("'filterModel' must be a JSON object or null.")
    nodes: list[FilterNodeIr] = []
    for field, entry in model.items():
        if not 0 < len(field) <= MAX_ID_LENGTH:
            raise malformed(f"A 'filterModel' key must be a column id of 1 to {MAX_ID_LENGTH} characters.")
        if not is_record(entry):
            raise malformed(f"filterModel['{field[:64]}'] must be a JSON object.")
        node = _column_entry(field, entry, schema, ctx)
        if node is not None:
            nodes.append(node)
    return _combine(nodes, True, "filterModel") if nodes else None


def merge_filters(native: FilterNodeIr | None, custom: FilterNodeIr | None) -> FilterNodeIr | None:
    """FilterTreeMerge: the native filter, then the custom filter, ANDed."""
    if native is None:
        return custom
    if custom is None:
        return native
    return {"type": "and", "nodes": [native, custom]}


