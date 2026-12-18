"""The SQL builder (`SqlQueryBuilder`): composes query text from fixed fragments, dialect-quoted schema names and placeholders. Nothing else enters the text."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..errors import INVALID_REQUEST, UNKNOWN_FIELD, UNSUPPORTED, CompileError
from ..ir import AggregationIr, ComparisonIr, FilterNodeIr, GroupSpecIr, PageIr, SortItemIr
from ..schema import Field, GridSchema
from ..sort import SortKey, effective_sort, grouped_sort
from .dialect import Anchor, CaseMode, Dialect, DialectName, Param, ScalarOp
from .grouping import GroupingPlan, column_id, output_name, resolve_grouping
from .params import ParameterBag
from .semantics import blank_is_null_or_empty, case_sensitivity, is_null_inclusive, ordering_case_sensitivity
from .values import Rounding, encode_value


@dataclass(frozen=True)
class Artifact:
    dialect: DialectName
    sql: str
    params: list[Param]

    def to_json_value(self) -> dict[str, object]:
        """The artifact as the runner compares it: dialect, sql, params, in that order."""
        return {"dialect": self.dialect, "sql": self.sql, "params": self.params}


@dataclass(frozen=True)
class BuildRequest:
    schema: GridSchema
    filter: FilterNodeIr | None = None
    sort: list[SortItemIr] | None = None
    page: PageIr | None = None
    #: EXP-1(b): the export columns, in order. None means every field (`SELECT *`).
    projection: list[str] | None = None
    group: GroupSpecIr | None = None
    aggregations: list[AggregationIr] | None = None


@dataclass(frozen=True)
class Context:
    schema: GridSchema
    dialect: Dialect
    bag: ParameterBag
    #: A drill-down condition: an exact match on the group key, so no case folding (SEM-1).
    group_key_match: bool = False


_SCALAR: dict[str, ScalarOp] = {"eq": "eq", "neq": "neq", "gt": "gt", "gte": "gte", "lt": "lt", "lte": "lte"}
_ANCHOR: dict[str, Anchor] = {"contains": "anywhere", "notContains": "anywhere", "startsWith": "start", "endsWith": "end"}
_FUNCTION = {"sum": "SUM", "min": "MIN", "max": "MAX", "avg": "AVG", "count": "COUNT"}


def _precondition(message: str) -> CompileError:
    return CompileError(INVALID_REQUEST, message)


def _field_of(name: str, context: Context) -> Field:
    field = context.schema.fields.get(name)
    if field is None:
        raise _precondition(f"Field '{name[:64]}' is not declared in the GridSchema: the allowlist runs before a compiler.")
    return field


def _column_of(name: str, context: Context) -> str:
    """The only place a schema name becomes SQL text: the field's plain column, quoted by the dialect."""
    field = _field_of(name, context)
    if field.sql is None:
        return context.dialect.quote_identifier(name)
    if field.sql.kind != "column":
        raise CompileError(
            UNSUPPORTED,
            f"Field '{name[:64]}' maps to a qualified column or an expression; no fixture pins their rendering, so this compiler reads plain columns only.",
        )
    return context.dialect.quote_identifier(field.sql.text)


def _fields_in(node: FilterNodeIr, into: dict[str, None] | None = None) -> dict[str, None]:
    found = {} if into is None else into
    if node["type"] == "comparison":
        found.setdefault(node["field"], None)
    elif node["type"] == "not":
        _fields_in(node["node"], found)
    else:
        for child in node["nodes"]:
            _fields_in(child, found)
    return found


def _rounding(op: str) -> Rounding:
    if op in ("gt", "lte"):
        return "floor"
    return "ceiling" if op in ("gte", "lt") else "none"


def _require_value(node: ComparisonIr) -> dict[str, Any]:
    value = node.get("value")
    if value is None:
        raise _precondition(f"Operator '{node['op']}' on field '{node['field'][:64]}' requires 'value'.")
    return dict(value)


def _scalar(column: str, field: Field, op: str, value: dict[str, Any], context: Context) -> str:
    mode: CaseMode = ordering_case_sensitivity(field, True) if context.group_key_match else case_sensitivity(field, op).mode
    encoded = encode_value(value, field, context.dialect.datetime_bounds_are_fixed_width, _rounding(op))
    return context.dialect.scalar(column, _SCALAR[op], encoded, field.type, mode, context.bag)


def _blank(column: str, field: Field, context: Context) -> str:
    if blank_is_null_or_empty(field.type) and not context.dialect.empty_string_is_null:
        return f"({column} IS NULL OR {column} = '')"
    return f"{column} IS NULL"


def _substring_condition(node: ComparisonIr, field: Field, column: str, context: Context) -> str:
    if field.type != "string":
        raise _precondition(f"Field '{node['field'][:64]}' is declared '{field.type}', but '{node['op']}' is a substring match and needs a string field.")
    value = _require_value(node)
    if value["type"] != "string":
        raise _precondition(f"Operator '{node['op']}' on field '{node['field'][:64]}' needs a string value: the coercion stage runs before a compiler.")
    mode = case_sensitivity(field, node["op"]).mode
    return context.dialect.substring(column, _ANCHOR[node["op"]], node["op"] == "notContains", value["value"], mode, context.bag)


def _set_condition(node: ComparisonIr, field: Field, column: str, context: Context, null_inclusive: bool) -> str:
    values = node.get("values")
    if values is None:
        raise _precondition(f"Operator '{node['op']}' on field '{node['field'][:64]}' requires 'values'.")
    if len(values) == 0:
        return "1 = 1" if node["op"] == "notIn" else "1 = 0"
    mode = case_sensitivity(field, node["op"]).mode
    encoded = [encode_value(value, field, context.dialect.datetime_bounds_are_fixed_width) for value in values]
    predicate = context.dialect.set_membership(column, node["op"] == "notIn", encoded, field.type, mode, context.bag)
    return f"({predicate} OR {column} IS NULL)" if null_inclusive else predicate


def _range_condition(node: ComparisonIr, field: Field, column: str, context: Context) -> str:
    if any(node.get(key) is None for key in ("from", "to", "fromInclusive", "toInclusive")):
        raise _precondition(f"Operator 'inRange' on field '{node['field'][:64]}' requires 'from', 'to', 'fromInclusive' and 'toInclusive'.")
    lower = _scalar(column, field, "gte" if node["fromInclusive"] else "gt", node["from"], context)
    upper = _scalar(column, field, "lte" if node["toInclusive"] else "lt", node["to"], context)
    return f"({lower} AND {upper})"


def _comparison(node: ComparisonIr, context: Context) -> str:
    field = _field_of(node["field"], context)
    column = _column_of(node["field"], context)
    op: str = node["op"]
    null_inclusive = is_null_inclusive(op)

    def inclusive(predicate: str) -> str:
        return f"({predicate} OR {column} IS NULL)" if null_inclusive else predicate

    if op == "blank":
        return _blank(column, field, context)
    if op == "notBlank":
        return f"NOT ({_blank(column, field, context)})"
    if op in ("true", "false"):
        return _scalar(column, field, "eq", {"type": "boolean", "value": op == "true"}, context)
    if op == "eq":
        value = node.get("value")
        if value is not None and value["type"] == "null":
            return f"{column} IS NULL"
        return _scalar(column, field, op, _require_value(node), context)
    if op in ("neq", "gt", "gte", "lt", "lte"):
        return inclusive(_scalar(column, field, op, _require_value(node), context))
    if op in _ANCHOR:
        return inclusive(_substring_condition(node, field, column, context))
    if op in ("in", "notIn"):
        return _set_condition(node, field, column, context, null_inclusive)
    if op == "inRange":
        return _range_condition(node, field, column, context)
    raise _precondition(f"Unknown comparison operator '{op[:64]}'.")


def _node(filter_node: FilterNodeIr, context: Context) -> str:
    kind = filter_node["type"]
    if kind == "and":
        return "(" + " AND ".join(_node(child, context) for child in filter_node["nodes"]) + ")"
    if kind == "or":
        return "(" + " OR ".join(_node(child, context) for child in filter_node["nodes"]) + ")"
    if kind == "not":
        # SEM-2: a NOT keeps the rows whose column is NULL, once per distinct column of the subtree in first-appearance order.
        nulls = "".join(f" OR {_column_of(name, context)} IS NULL" for name in _fields_in(filter_node["node"]))
        return f"(NOT ({_node(filter_node['node'], context)}){nulls})"
    return _comparison(filter_node, context)


def _column_list(names: list[str], context: Context) -> str:
    parts = []
    for name in names:
        column = _column_of(name, context)
        alias = context.dialect.quote_identifier(name)
        parts.append(column if column == alias else f"{column} AS {alias}")
    return ", ".join(parts)


def _aggregate_call(aggregation: AggregationIr, context: Context) -> str:
    call = f"{_FUNCTION[aggregation['func']]}({_column_of(aggregation['field'], context)})"
    return f"COALESCE({call}, 0)" if aggregation["func"] == "sum" else call


def _grouped_target(sort_field: str, group_column: str, aggregations: list[AggregationIr], context: Context) -> tuple[str, Field]:
    """GRP-4: a grouped level orders only by its group column or one of its aggregates; a key that names two is ambiguous."""
    matches = [aggregation for aggregation in aggregations if column_id(aggregation) == sort_field]
    if len(matches) > 1:
        raise _precondition(f"Ambiguous ORDER BY target for a grouped level: '{sort_field[:64]}' matches {len(matches)} aggregations. Give each valueCol a distinct id.")
    if matches and sort_field == group_column:
        raise _precondition(
            f"Ambiguous ORDER BY target for a grouped level: '{sort_field[:64]}' is this level's group column and the id of an aggregation. Give the aggregation a distinct id."
        )
    if matches:
        return _aggregate_call(matches[0], context), _field_of(matches[0]["field"], context)
    if sort_field == group_column:
        return _column_of(sort_field, context), _field_of(sort_field, context)
    raise CompileError(
        UNKNOWN_FIELD,
        f"A grouped query can be ordered only by its group column ('{group_column[:64]}') or by one of its aggregations, not by '{sort_field[:64]}'.",
    )


def _order_by(request: BuildRequest, plan: GroupingPlan | None, context: Context) -> str:
    items = [SortKey(field=item["field"], direction=item["direction"], nulls=item["nullsPosition"]) for item in (request.sort or [])]
    level = plan is not None and plan.group_column is not None
    if plan is not None and plan.group_column is not None:
        keys = grouped_sort(items, plan.group_column, [column_id(aggregation) for aggregation in plan.aggregations])
    else:
        keys = effective_sort(items, request.schema)
    ordered: set[str] = set()
    rendered = []
    for key in keys:
        if plan is not None and plan.group_column is not None:
            column, field = _grouped_target(key.field, plan.group_column, plan.aggregations, context)
        else:
            column, field = _column_of(key.field, context), _field_of(key.field, context)
        mode = ordering_case_sensitivity(field, level, key.appended)
        # SEM-6: a tiebreaker on a text column the sort already orders by folds nothing, whatever the request's own key did.
        already_ordered = column in ordered
        ordered.add(column)
        if already_ordered and key.appended and field.type == "string":
            mode = "sensitive"
        rendered.append(context.dialect.sort_key(column, key.direction, key.nulls, mode))
    return ", ".join(rendered)


def _where(filter_node: FilterNodeIr | None, drill_down: FilterNodeIr | None, context: Context) -> str | None:
    """GRP-5: the drill-down path and the user's filter, the path first, as one condition."""
    path = None if drill_down is None else _node(drill_down, Context(context.schema, context.dialect, context.bag, True))
    user = None if filter_node is None else _node(filter_node, context)
    if path is not None and user is not None:
        return f"({path} AND {user})"
    return path if path is not None else user


def _projection_of(request: BuildRequest, plan: GroupingPlan | None, context: Context) -> str:
    if plan is None:
        return "*" if request.projection is None else _column_list(request.projection, context)
    if plan.group_column is None:
        return _column_list(list(request.schema.fields), context)
    items = [f"{_column_of(plan.group_column, context)} AS {context.dialect.quote_identifier(plan.group_column)}"]
    for aggregation in plan.aggregations:
        items.append(f"{_aggregate_call(aggregation, context)} AS {context.dialect.quote_identifier(output_name(aggregation))}")
    return ", ".join(items)


def _new_context(schema: GridSchema, dialect: Dialect) -> Context:
    return Context(schema, dialect, ParameterBag(dialect))


def build(request: BuildRequest, dialect: Dialect) -> Artifact:
    """The page query: projection, WHERE, GROUP BY, ORDER BY with its tiebreaker, and the row window."""
    if request.projection is not None and len(request.projection) == 0:
        raise _precondition("An export projection is empty: leave it out for the default.")
    if request.projection is not None and request.group is not None:
        raise _precondition("A request carries both a group and an export projection: an export discards group state before it gets here.")
    context = _new_context(request.schema, dialect)
    plan = resolve_grouping(request.group, request.aggregations)
    sql = f"SELECT {_projection_of(request, plan, context)} FROM {dialect.quote_identifier(request.schema.source)}"
    predicate = _where(request.filter, None if plan is None else plan.drill_down, context)
    if predicate is not None:
        sql += f" WHERE {predicate}"
    if plan is not None and plan.group_column is not None:
        sql += f" GROUP BY {_column_of(plan.group_column, context)}"
    sql += f" ORDER BY {_order_by(request, plan, context)}"
    page = request.page
    if page is not None and page["mode"] == "range":
        sql += " " + dialect.paging(page["startRow"], page["endRow"] - page["startRow"], context.bag)
    return Artifact(dialect=dialect.name, sql=sql, params=context.bag.values)


def build_count(request: BuildRequest, dialect: Dialect) -> Artifact:
    """CNT-1 to CNT-8: the number of rows the request would page through, or of groups at a grouped level. No sort, no page."""
    context = _new_context(request.schema, dialect)
    plan = resolve_grouping(request.group, request.aggregations)
    table = dialect.quote_identifier(request.schema.source)
    grouped = None if plan is None or plan.group_column is None else _column_of(plan.group_column, context)
    inner = f"SELECT COUNT(*) FROM {table}" if grouped is None else f"SELECT {grouped} FROM {table}"
    predicate = _where(request.filter, None if plan is None else plan.drill_down, context)
    if predicate is not None:
        inner += f" WHERE {predicate}"
    if grouped is None:
        return Artifact(dialect=dialect.name, sql=inner, params=context.bag.values)
    return Artifact(dialect=dialect.name, sql=f"SELECT COUNT(*) FROM ({inner} GROUP BY {grouped}) craticula_count", params=context.bag.values)


@dataclass(frozen=True)
class SetValuesBuildRequest:
    schema: GridSchema
    col_id: str
    filter: FilterNodeIr | None
    #: The resolved cap: `min(requested or default, maximum)`, always positive.
    row_limit: int


def build_set_values(request: SetValuesBuildRequest, dialect: Dialect) -> Artifact:
    """GRP-6: the distinct values of one column, ordered by it, capped, with no offset and no tiebreaker."""
    if request.row_limit <= 0:
        raise _precondition(f"A set-values row limit must be positive, not {request.row_limit}.")
    context = _new_context(request.schema, dialect)
    column = _column_of(request.col_id, context)
    sql = f"{'SELECT' if dialect.distinct_values_use_group_by else 'SELECT DISTINCT'} {column} FROM {dialect.quote_identifier(request.schema.source)}"
    predicate = _where(request.filter, None, context)
    if predicate is not None:
        sql += f" WHERE {predicate}"
    if dialect.distinct_values_use_group_by:
        sql += f" GROUP BY {column}"
    mode = ordering_case_sensitivity(_field_of(request.col_id, context), True)
    sql += f" ORDER BY {dialect.sort_key(column, 'asc', 'last', mode)} {dialect.row_limit(request.row_limit, context.bag)}"
    return Artifact(dialect=dialect.name, sql=sql, params=context.bag.values)
