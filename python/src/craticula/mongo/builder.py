"""The MongoDB builder: an aggregation pipeline from fixed operator names, schema-declared paths and values as data members (SEC-2, MDB-1 to MDB-12)."""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field, replace
from typing import Any, cast

from ..errors import INVALID_REQUEST, CompileError
from ..ir import AggregationIr, ComparisonIr, FilterNodeIr, GroupSpecIr, PageIr, SortItemIr
from ..schema import Field, GridSchema
from ..sort import SortKey, effective_sort, grouped_sort
from ..sql.dialect import CaseMode
from ..sql.grouping import GroupingPlan, column_id, output_name, resolve_grouping
from ..sql.semantics import CaseMechanism, blank_is_null_or_empty, case_sensitivity, is_null_inclusive, ordering_case_sensitivity
from .ejson import encode_ejson
from .regex import escape_regex

Doc = dict[str, Any]

_GROUP_KEY_BUCKET = "__groupNullBucket"
_GROUP_KEY_PATH = "_id"
_COUNT_DROPPED = frozenset({"$skip", "$limit", "$project", "$sort", "$addFields", "$unset"})
_SCALAR_OPERATOR = {"eq": "$eq", "neq": "$ne", "gt": "$gt", "gte": "$gte", "lt": "$lt", "lte": "$lte"}


@dataclass(frozen=True)
class MongoRequest:
    schema: GridSchema
    filter: FilterNodeIr | None = None
    sort: list[SortItemIr] | None = None
    page: PageIr | None = None
    #: EXP-1(b): the export columns, in order.
    projection: list[str] | None = None
    group: GroupSpecIr | None = None
    aggregations: list[AggregationIr] | None = None
    max_query_time_ms: int | None = None


@dataclass(frozen=True)
class MongoQuery:
    pipeline: list[Doc]
    collation: Doc | None = None
    max_time_ms: int | None = None


@dataclass
class CollationSink:
    required: bool = False
    exact_string_comparisons: bool = False
    exact_string_sort_keys: list[str] = dataclass_field(default_factory=list)


@dataclass(frozen=True)
class Context:
    schema: GridSchema
    sink: CollationSink
    group_key_match: bool = False
    exact_string_comparison: bool = False


@dataclass(frozen=True)
class SortKeyPlan:
    bucket: str
    path: str
    direction: str
    nulls: str
    exact_field: str | None = None


def _failure(message: str) -> CompileError:
    return CompileError(INVALID_REQUEST, message)


def _field_of(name: str, context: Context) -> Field:
    field = context.schema.fields.get(name)
    if field is None:
        raise _failure(f"Field '{name[:64]}' is not declared in the GridSchema: the allowlist runs before a compiler.")
    return field


def _path_of(name: str, context: Context) -> str:
    """The only place a schema name becomes a document key or a field reference: the field's `mongoPath`, else its name."""
    return _field_of(name, context).mongo_path or name


def _reference(path: str) -> str:
    return "$" + path


def _is_null(value: Any) -> Doc:
    return {"$eq": [value, None]}


def _expr(value: Any) -> Doc:
    return {"$expr": value}


def _literal(value: Any) -> Doc:
    return {"$literal": value}


def _stage(name: str, body: Any) -> Doc:
    return {name: body}


def _record_collation_need(mode: CaseMode, context: Context) -> None:
    if mode == "insensitive":
        context.sink.required = True


def _resolve_mode(field: Field, field_name: str, op: str, family: CaseMechanism, context: Context) -> CaseMode:
    if context.group_key_match:
        mode = ordering_case_sensitivity(field, True)
    else:
        decision = case_sensitivity(field, op)
        if decision.mode == "insensitive" and decision.mechanism != family:
            raise _failure(
                f"Operator '{op}' on field '{field_name[:64]}' resolves to the '{decision.mechanism}' case-insensitivity mechanism, but is rendered through "
                f"the '{family}' family: SEM-1 requires one mechanism per field."
            )
        mode = decision.mode
    if family == "collation":
        _record_collation_need(mode, context)
        if mode == "sensitive":
            context.sink.exact_string_comparisons = True
    return mode


def _needs_exact_escape(mode: CaseMode, context: Context) -> bool:
    return context.exact_string_comparison and mode == "sensitive"


def _require_value(node: ComparisonIr) -> dict[str, Any]:
    value = node.get("value")
    if value is None:
        raise _failure(f"Operator '{node['op']}' on field '{node['field'][:64]}' requires 'value'.")
    return cast(dict[str, Any], value)


def _scalar(path: str, field: Field, field_name: str, op: str, value: dict[str, Any], context: Context) -> Doc:
    mode = _resolve_mode(field, field_name, op, "collation", context)
    encoded = encode_ejson(value, field, field_name)
    operator = _SCALAR_OPERATOR[op]
    if _needs_exact_escape(mode, context):
        return _expr({operator: [_reference(path), _literal(encoded)]})
    return {path: {operator: encoded}}


def _blank(path: str, field: Field, negated: bool) -> Doc:
    if blank_is_null_or_empty(field.type):
        return {path: {"$nin" if negated else "$in": [None, ""]}}
    return {path: {"$ne": None} if negated else None}


def _null_inclusive(predicate: Doc, op: str, path: str) -> Doc:
    return {"$or": [predicate, {path: None}]} if is_null_inclusive(op) else predicate


def _anchored(op: str, escaped: str) -> str:
    if op == "startsWith":
        return "^" + escaped
    return escaped + "$" if op == "endsWith" else escaped


def _substring(path: str, field: Field, node: ComparisonIr, context: Context) -> Doc:
    mode = _resolve_mode(field, node["field"], node["op"], "patternMatch", context)
    if field.type != "string":
        raise _failure(f"Field '{node['field'][:64]}' is declared '{field.type}', but '{node['op']}' is a substring match and needs a string field.")
    value = _require_value(node)
    if value["type"] != "string":
        raise _failure(f"Operator '{node['op']}' on field '{node['field'][:64]}' needs a string value: the coercion stage runs before a compiler.")
    pattern = _anchored(node["op"], escape_regex(value["value"]))
    regex: Doc = {"$regex": pattern, "$options": "i"} if mode == "insensitive" else {"$regex": pattern}
    return {path: {"$not": regex} if node["op"] == "notContains" else regex}


def _set_condition(path: str, field: Field, node: ComparisonIr, context: Context) -> Doc:
    mode = _resolve_mode(field, node["field"], node["op"], "collation", context)
    values = node.get("values")
    if values is None:
        raise _failure(f"Operator '{node['op']}' on field '{node['field'][:64]}' requires 'values'.")
    negated = node["op"] == "notIn"
    encoded = [encode_ejson(value, field, node["field"]) for value in values]
    if _needs_exact_escape(mode, context):
        membership = {"$in": [_reference(path), [_literal(item) for item in encoded]]}
        return _expr({"$not": [membership]} if negated else membership)
    return {path: {"$nin" if negated else "$in": encoded}}


def _range_condition(path: str, field: Field, node: ComparisonIr, context: Context) -> Doc:
    if any(node.get(key) is None for key in ("from", "to", "fromInclusive", "toInclusive")):
        raise _failure(f"Operator 'inRange' on field '{node['field'][:64]}' requires 'from', 'to', 'fromInclusive' and 'toInclusive'.")
    lower_op = "gte" if node["fromInclusive"] else "gt"
    upper_op = "lte" if node["toInclusive"] else "lt"
    mode = _resolve_mode(field, node["field"], lower_op, "collation", context)
    lower = encode_ejson(node["from"], field, node["field"])
    upper = encode_ejson(node["to"], field, node["field"])
    if _needs_exact_escape(mode, context):
        return _expr({"$and": [{_SCALAR_OPERATOR[lower_op]: [_reference(path), _literal(lower)]}, {_SCALAR_OPERATOR[upper_op]: [_reference(path), _literal(upper)]}]})
    return {path: {_SCALAR_OPERATOR[lower_op]: lower, _SCALAR_OPERATOR[upper_op]: upper}}


def _comparison(node: ComparisonIr, context: Context) -> Doc:
    field = _field_of(node["field"], context)
    path = _path_of(node["field"], context)
    op: str = node["op"]
    if op == "blank":
        return _blank(path, field, False)
    if op == "notBlank":
        return _blank(path, field, True)
    if op in ("true", "false"):
        return _scalar(path, field, node["field"], "eq", {"type": "boolean", "value": op == "true"}, context)
    if op in _SCALAR_OPERATOR:
        return _null_inclusive(_scalar(path, field, node["field"], op, _require_value(node), context), op, path)
    if op in ("contains", "notContains", "startsWith", "endsWith"):
        return _null_inclusive(_substring(path, field, node, context), op, path)
    if op in ("in", "notIn"):
        values = node.get("values")
        if values is not None and len(values) == 0:
            return {path: {"$nin" if op == "notIn" else "$in": []}}
        return _null_inclusive(_set_condition(path, field, node, context), op, path)
    if op == "inRange":
        return _range_condition(path, field, node, context)
    raise _failure(f"Unknown comparison operator '{op[:64]}'.")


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


def _node(filter_node: FilterNodeIr, context: Context) -> Doc:
    kind = filter_node["type"]
    if kind in ("and", "or"):
        return {"$and" if kind == "and" else "$or": [_node(child, context) for child in filter_node["nodes"]]}
    if kind == "not":
        clauses: list[Any] = [{"$nor": [_node(filter_node["node"], context)]}]
        for name in _fields_in(filter_node["node"]):
            clauses.append({_path_of(name, context): None})
        return {"$or": clauses}
    return _comparison(filter_node, context)


def _match(filter_node: FilterNodeIr | None, drill_down: FilterNodeIr | None, context: Context) -> Doc | None:
    path = None if drill_down is None else _node(drill_down, replace(context, group_key_match=True))
    user = None if filter_node is None else _node(filter_node, context)
    if path is not None and user is not None:
        return {"$and": [path, user]}
    return path if path is not None else user


def _accumulator(aggregation: AggregationIr, context: Context) -> Doc:
    reference = _reference(_path_of(aggregation["field"], context))
    func = aggregation["func"]
    if func in ("sum", "min", "max", "avg"):
        return {"$" + func: reference}
    return {"$sum": {"$cond": [_is_null(reference), 0, 1]}}


def _group_stage(group_column: str, aggregations: list[AggregationIr], context: Context) -> Doc:
    group: Doc = {"_id": _reference(_path_of(group_column, context))}
    for aggregation in aggregations:
        output = output_name(aggregation)
        if output in group:
            raise _failure(
                f"An aggregation resolves to the output name '{output[:64]}', which collides with another aggregation's output name or the grouped level's own "
                "bucket key: a $group stage is a document, so the later one would silently replace the earlier."
            )
        group[output] = _accumulator(aggregation, context)
    return group


def _projection(fields: list[str], context: Context) -> Doc:
    body: Doc = {}
    for name in fields:
        path = _path_of(name, context)
        body[name] = 1 if path == name else _reference(path)
    body["_id"] = 0
    return body


def _grouped_target(sort_field: str, plan: GroupingPlan, group_column: str, context: Context) -> tuple[str, str, Field]:
    matches = [aggregation for aggregation in plan.aggregations if column_id(aggregation) == sort_field]
    if len(matches) > 1:
        raise _failure(f"Ambiguous $sort target for a grouped level: '{sort_field[:64]}' matches {len(matches)} aggregations. Give each valueCol a distinct id.")
    if matches and sort_field == group_column:
        raise _failure(
            f"Ambiguous $sort target for a grouped level: '{sort_field[:64]}' is this level's group column and the id of an aggregation. Give the aggregation a distinct id."
        )
    if matches:
        output = output_name(matches[0])
        return f"__{output}NullBucket", output, _field_of(matches[0]["field"], context)
    if sort_field == group_column:
        return _GROUP_KEY_BUCKET, _GROUP_KEY_PATH, _field_of(sort_field, context)
    raise _failure(f"A grouped query can be ordered only by its group column ('{group_column[:64]}') or by one of its aggregations, not by '{sort_field[:64]}'.")


def _sort_plan(request: MongoRequest, plan: GroupingPlan | None, context: Context) -> list[SortKeyPlan]:
    items = [SortKey(field=item["field"], direction=item["direction"], nulls=item["nullsPosition"]) for item in (request.sort or [])]
    group_column = None if plan is None else plan.group_column
    if plan is not None and group_column is not None:
        keys = grouped_sort(items, group_column, [column_id(aggregation) for aggregation in plan.aggregations])
    else:
        keys = effective_sort(items, request.schema)
    result: list[SortKeyPlan] = []
    for key in keys:
        if plan is not None and group_column is not None:
            bucket, path, field = _grouped_target(key.field, plan, group_column, context)
        else:
            bucket, path, field = f"__{key.field}NullBucket", _path_of(key.field, context), _field_of(key.field, context)
        mode = ordering_case_sensitivity(field, group_column is not None, key.appended)
        _record_collation_need(mode, context)
        if mode == "sensitive":
            context.sink.exact_string_sort_keys.append(key.field)
        repeats = key.appended and any(earlier.path == path for earlier in result)
        result.append(SortKeyPlan(bucket, path, key.direction, key.nulls, f"__{key.field}ExactKey" if repeats else None))
    return result


def _claim(claimed: dict[str, str], key: SortKeyPlan) -> None:
    owner = claimed.get(key.bucket)
    if owner is None:
        claimed[key.bucket] = key.path
        return
    if owner == key.path:
        raise _failure(f"The sort names '{key.path[:64]}' twice outside SEM-6's exact tiebreaker (MDB-10): a $sort document holds a path once.")
    raise _failure(
        f"The sort keys '{key.path[:64]}' and '{owner[:64]}' both emulate null placement through the bucket field '{key.bucket[:64]}', which can hold only one of them; "
        f"'{_GROUP_KEY_BUCKET}' is reserved for a grouped level's own _id key, so rename the aggregation whose output name is 'group'."
    )


def _sort_stages(stages: list[Doc], keys: list[SortKeyPlan]) -> None:
    """MDB-8 and MDB-10: the null-bucket `$addFields`, the `$sort`, and the `$unset` that removes the helper fields."""
    buckets: Doc = {}
    sort: Doc = {}
    unset: list[str] = []
    claimed: dict[str, str] = {}
    for key in keys:
        exact = key.exact_field
        if exact is not None:
            if exact in claimed:
                raise _failure(f"The sort key '{key.path[:64]}' needs the exact-tiebreaker field '{exact[:64]}' more than once (MDB-10).")
            claimed[exact] = key.path
            buckets[exact] = {"$toHashedIndexKey": _reference(key.path)}
            sort[exact] = 1 if key.direction == "asc" else -1
            unset.append(exact)
            continue
        _claim(claimed, key)
        buckets[key.bucket] = {"$cond": [_is_null(_reference(key.path)), 1, 0]}
        sort[key.bucket] = 1 if key.nulls == "last" else -1
        sort[key.path] = 1 if key.direction == "asc" else -1
        unset.append(key.bucket)
    stages.extend([_stage("$addFields", buckets), _stage("$sort", sort), _stage("$unset", unset[0] if len(unset) == 1 else unset)])


def _compose(request: MongoRequest, context: Context) -> list[Doc]:
    plan = resolve_grouping(request.group, request.aggregations)
    stages: list[Doc] = []
    matched = _match(request.filter, None if plan is None else plan.drill_down, context)
    if matched is not None:
        stages.append(_stage("$match", matched))
    if plan is not None and plan.group_column is not None:
        stages.append(_stage("$group", _group_stage(plan.group_column, plan.aggregations, context)))
    _sort_stages(stages, _sort_plan(request, plan, context))
    page = request.page
    if page is not None and page["mode"] == "range":
        stages.extend([_stage("$skip", page["startRow"]), _stage("$limit", page["endRow"] - page["startRow"])])
    if plan is not None and plan.group_column is None:
        stages.append(_stage("$project", _projection(list(request.schema.fields), context)))
    elif plan is None and request.projection is not None:
        stages.append(_stage("$project", _projection(request.projection, context)))
    return stages


def _assemble(stages: list[Doc], sink: CollationSink, suppress: bool) -> MongoQuery:
    collation = {"locale": "en", "strength": 2} if sink.required and not suppress else None
    return MongoQuery(pipeline=stages, collation=collation)


def _pipeline_of(request: MongoRequest) -> MongoQuery:
    if request.projection is not None and len(request.projection) == 0:
        raise _failure("An export projection is empty: leave it out for the default.")
    if request.projection is not None and request.group is not None:
        raise _failure("A request carries both a group and an export projection: an export discards group state before it gets here.")
    suppress = request.group is not None
    sink = CollationSink()
    stages = _compose(request, Context(request.schema, sink))
    if not sink.required or suppress:
        return _assemble(stages, sink, suppress)
    if sink.exact_string_sort_keys:
        names = "', '".join(key[:64] for key in sink.exact_string_sort_keys)
        raise _failure(
            f"The sort orders '{names}', declared caseSensitivity: \"sensitive\", while another construct in the same request needs SEM-1's case-insensitive "
            "collation; MongoDB's collation is a query-level option with no per-stage form (MDB-9). Split the request, or declare the fields with one case sensitivity."
        )
    if not sink.exact_string_comparisons:
        return _assemble(stages, sink, suppress)
    exact_sink = CollationSink()
    return _assemble(_compose(request, Context(request.schema, exact_sink, exact_string_comparison=True)), exact_sink, suppress)


def _require_positive_limit(limit: int | None) -> None:
    if limit is not None and limit <= 0:
        raise _failure(f"maxQueryTimeMs must be positive when set, not {limit} (TL-4).")


def build(request: MongoRequest) -> MongoQuery:
    """The page query. TL-3: an unpaginated request never carries the time limit."""
    _require_positive_limit(request.max_query_time_ms)
    query = _pipeline_of(request)
    if (request.page or {"mode": "none"})["mode"] == "none" or request.max_query_time_ms is None:
        return query
    return replace(query, max_time_ms=request.max_query_time_ms)


def build_count(request: MongoRequest) -> MongoQuery:
    """CNT-1 to CNT-8: the pipeline of the request without paging, projection and sort, ending in `$count`."""
    _require_positive_limit(request.max_query_time_ms)
    query = _pipeline_of(replace(request, page={"mode": "none"}, projection=None, sort=None))
    stages = [item for item in query.pipeline if next(iter(item)) not in _COUNT_DROPPED]
    stages.append(_stage("$count", "count"))
    return MongoQuery(pipeline=stages, collation=query.collation, max_time_ms=request.max_query_time_ms)


@dataclass(frozen=True)
class MongoSetValuesRequest:
    schema: GridSchema
    col_id: str
    filter: FilterNodeIr | None
    row_limit: int
    max_query_time_ms: int | None = None


def build_set_values(request: MongoSetValuesRequest) -> MongoQuery:
    """GRP-6: the distinct values of one column, ordered by it, capped."""
    _require_positive_limit(request.max_query_time_ms)
    if request.row_limit <= 0:
        raise _failure(f"A set-values row limit must be positive, not {request.row_limit}.")
    sink = CollationSink()
    context = Context(request.schema, sink)
    path = _path_of(request.col_id, context)
    stages: list[Doc] = []
    matched = _match(request.filter, None, context)
    if matched is not None:
        stages.append(_stage("$match", matched))
    stages.append(_stage("$group", {"_id": _reference(path)}))
    _sort_stages(stages, [SortKeyPlan(_GROUP_KEY_BUCKET, _GROUP_KEY_PATH, "asc", "last")])
    stages.append(_stage("$limit", request.row_limit))
    query = _assemble(stages, sink, True)
    return query if request.max_query_time_ms is None else replace(query, max_time_ms=request.max_query_time_ms)


def to_artifact(query: MongoQuery) -> Any:
    """The artifact: the bare pipeline, or `{pipeline, collation, maxTimeMS}` with the members in that order (MDB-7, TL-1)."""
    if query.collation is None and query.max_time_ms is None:
        return list(query.pipeline)
    artifact: Doc = {"pipeline": list(query.pipeline)}
    if query.collation is not None:
        artifact["collation"] = query.collation
    if query.max_time_ms is not None:
        artifact["maxTimeMS"] = query.max_time_ms
    return artifact
