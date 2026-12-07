"""The search builder: an OpenSearch or Elasticsearch body from fixed query names, schema-declared field names and values as data members (OSE-0 to OSE-15)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, cast

from ..errors import INVALID_REQUEST, CompileError
from ..ir import AggregationIr, ComparisonIr, FilterNodeIr, GroupSpecIr, PageIr, SortItemIr
from ..schema import Field, GridSchema
from ..sort import SortKey, effective_sort, grouped_sort
from ..sql.dialect import CaseMode
from ..sql.grouping import column_id, output_name, resolve_grouping
from ..sql.semantics import CaseMechanism, blank_is_null_or_empty, case_sensitivity, is_null_inclusive, ordering_case_sensitivity
from .escape import escape_search_regex, escape_wildcard
from .json import encode_search, format_for

Doc = dict[str, Any]


@dataclass(frozen=True)
class SearchRequest:
    schema: GridSchema
    filter: FilterNodeIr | None = None
    sort: list[SortItemIr] | None = None
    page: PageIr | None = None
    group: GroupSpecIr | None = None
    aggregations: list[AggregationIr] | None = None
    max_query_time_ms: int | None = None


@dataclass(frozen=True)
class Target:
    config: Field
    raw: str
    keyword: str
    normalized: str | None


@dataclass(frozen=True)
class Context:
    schema: GridSchema
    group_key_match: bool = False


_AGGREGATION = {"sum": "sum", "min": "min", "max": "max", "avg": "avg", "count": "value_count"}


def _failure(message: str) -> CompileError:
    return CompileError(INVALID_REQUEST, message)


def _resolve(name: str, context: Context) -> Target:
    """SC-4, OSE-6: the three search names of a field. Only these, from the schema, ever become a key."""
    config = context.schema.fields.get(name)
    if config is None:
        raise _failure(f"Field '{name[:64]}' is not declared in the GridSchema: the allowlist runs before a compiler.")
    search = config.search
    raw = (search.field if search is not None and search.field else None) or name
    keyword = (search.keyword_sub_field if search is not None and search.keyword_sub_field else None) or raw
    normalized = search.normalized_sub_field if search is not None else None
    return Target(config, raw, keyword, normalized)


def _must_not(clause: Any) -> Doc:
    return {"bool": {"must_not": clause}}


def _exists(raw: str) -> Doc:
    return {"exists": {"field": raw}}


def _should(clauses: list[Any]) -> Doc:
    return {"bool": {"should": clauses, "minimum_should_match": 1}}


def _term_of(key: str, body: Any) -> Doc:
    return {"term": {key: body}}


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


def _require_value(node: ComparisonIr) -> dict[str, Any]:
    value = node.get("value")
    if value is None:
        raise _failure(f"Operator '{node['op']}' on field '{node['field'][:64]}' requires 'value'.")
    return cast(dict[str, Any], value)


def _resolve_mode(target: Target, field_name: str, op: str, family: CaseMechanism, context: Context) -> CaseMode:
    if context.group_key_match:
        return ordering_case_sensitivity(target.config, True)
    decision = case_sensitivity(target.config, op)
    if decision.mode == "insensitive" and decision.mechanism != family:
        raise _failure(
            f"Operator '{op}' on field '{field_name[:64]}' resolves to the '{decision.mechanism}' case-insensitivity mechanism, but is rendered through "
            f"the '{family}' family: SEM-1 requires one mechanism per field."
        )
    return decision.mode


def _blank(target: Target) -> Doc:
    if blank_is_null_or_empty(target.config.type):
        return _should([_must_not(_exists(target.raw)), _term_of(target.keyword, {"value": ""})])
    return _must_not(_exists(target.raw))


def _null_inclusive(affirmative: Doc, op: str, target: Target) -> Doc:
    return _should([_must_not(affirmative), _must_not(_exists(target.raw))]) if is_null_inclusive(op) else affirmative


def _term(target: Target, field_name: str, op: str, value: dict[str, Any], context: Context) -> Doc:
    mode = _resolve_mode(target, field_name, op, "collation", context)
    encoded = encode_search(value, target.config, field_name)
    if target.config.type != "string":
        return _term_of(target.raw, encoded)
    body: Doc = {"value": encoded}
    if mode == "insensitive":
        body["case_insensitive"] = True
    return _term_of(target.keyword, body)


def _set_condition(target: Target, node: ComparisonIr, context: Context) -> Doc:
    mode = _resolve_mode(target, node["field"], node["op"], "collation", context)
    values = node.get("values")
    if values is None:
        raise _failure(f"Operator '{node['op']}' on field '{node['field'][:64]}' requires 'values'.")
    is_text = target.config.type == "string"
    if is_text and mode == "insensitive":
        return _should([_term_of(target.keyword, {"value": encode_search(value, target.config, node["field"]), "case_insensitive": True}) for value in values])
    return {"terms": {(target.keyword if is_text else target.raw): [encode_search(value, target.config, node["field"]) for value in values]}}


def _ordering_target(target: Target, mode: CaseMode, field_name: str, construct: str) -> str:
    """OSE-6, SEM-1: the name a range or a sort addresses. A case-insensitive text field must have paid for a normalised sub-field."""
    if target.config.type != "string":
        return target.raw
    if mode != "insensitive":
        return target.keyword
    if target.normalized is None:
        raise _failure(
            f"Field '{field_name[:64]}' is a case-insensitive string and this {construct} orders by it, but the schema declares no 'physical.search.normalizedSubField': "
            "a range query has no case-insensitive parameter in the pinned subset, so case-insensitive ordering is an index-time cost this field has not paid. "
            'Declare the sub-field, or declare the field caseSensitivity: "sensitive".'
        )
    return target.normalized


def _range_condition(target: Target, node: ComparisonIr, context: Context) -> Doc:
    body: Doc = {}
    mechanism_op: str = node["op"]
    if node["op"] == "inRange":
        if any(node.get(key) is None for key in ("from", "to", "fromInclusive", "toInclusive")):
            raise _failure(f"Operator 'inRange' on field '{node['field'][:64]}' requires 'from', 'to', 'fromInclusive' and 'toInclusive'.")
        lower = "gte" if node["fromInclusive"] else "gt"
        upper = "lte" if node["toInclusive"] else "lt"
        body[lower] = encode_search(node["from"], target.config, node["field"])
        body[upper] = encode_search(node["to"], target.config, node["field"])
        mechanism_op = lower
    else:
        body[node["op"]] = encode_search(_require_value(node), target.config, node["field"])
    mode = _resolve_mode(target, node["field"], mechanism_op, "collation", context)
    fmt = format_for(target.config.type)
    if fmt is not None:
        body["format"] = fmt
    return {"range": {_ordering_target(target, mode, node["field"], "range query"): body}}


def _wildcard_of(op: str, escaped: str) -> str:
    if op == "startsWith":
        return escaped + "*"
    return "*" + escaped if op == "endsWith" else "*" + escaped + "*"


def _substring_condition(target: Target, node: ComparisonIr, context: Context) -> Doc:
    if target.config.type != "string":
        raise _failure(f"Field '{node['field'][:64]}' is declared '{target.config.type}', but '{node['op']}' is a substring match and needs a string field.")
    mode = _resolve_mode(target, node["field"], node["op"], "patternMatch", context)
    value = _require_value(node)
    if value["type"] != "string":
        raise _failure(f"Operator '{node['op']}' on field '{node['field'][:64]}' needs a string value: the coercion stage runs before a compiler.")
    if target.config.search_mode == "analyzed" and node["op"] in ("contains", "notContains"):
        if mode != "insensitive":
            raise _failure(
                f"Field '{node['field'][:64]}' declares searchMode 'analyzed' and caseSensitivity 'sensitive', and '{node['op']}' has no rendering that satisfies both: "
                "a match is resolved by the field's own analyzer, which lowercases (SEM-1). Declare searchMode 'substring' or caseSensitivity 'insensitive'."
            )
        return {"match": {target.raw: {"query": value["value"], "operator": "and"}}}
    pattern = _wildcard_of(node["op"], escape_wildcard(value["value"]))
    body: Doc = {"value": pattern}
    if mode == "insensitive":
        body["case_insensitive"] = True
    return {"wildcard": {target.keyword: body}}


def _comparison(node: ComparisonIr, context: Context) -> Doc:
    target = _resolve(node["field"], context)
    op: str = node["op"]
    if op == "blank":
        return _blank(target)
    if op == "notBlank":
        return _must_not(_blank(target))
    if op in ("true", "false"):
        return _term(target, node["field"], "eq", {"type": "boolean", "value": op == "true"}, context)
    if op == "eq":
        value = node.get("value")
        if value is not None and value["type"] == "null":
            return _must_not(_exists(target.raw))
        return _null_inclusive(_term(target, node["field"], op, _require_value(node), context), op, target)
    if op == "neq":
        return _null_inclusive(_term(target, node["field"], op, _require_value(node), context), op, target)
    if op in ("gt", "gte", "lt", "lte", "inRange"):
        return _range_condition(target, node, context)
    if op in ("contains", "notContains", "startsWith", "endsWith"):
        return _null_inclusive(_substring_condition(target, node, context), op, target)
    if op in ("in", "notIn"):
        values = node.get("values")
        if values is not None and len(values) == 0:
            return {"match_all" if op == "notIn" else "match_none": {}}
        return _null_inclusive(_set_condition(target, node, context), op, target)
    raise _failure(f"Unknown comparison operator '{op[:64]}'.")


def _node(filter_node: FilterNodeIr, context: Context) -> Doc:
    kind = filter_node["type"]
    if kind == "and":
        return {"bool": {"must": [_node(child, context) for child in filter_node["nodes"]]}}
    if kind == "or":
        return _should([_node(child, context) for child in filter_node["nodes"]])
    if kind == "not":
        clauses: list[Any] = [{"bool": {"must_not": [_node(filter_node["node"], context)]}}]
        for name in _fields_in(filter_node["node"]):
            clauses.append(_must_not(_exists(_resolve(name, context).raw)))
        return _should(clauses)
    return _comparison(filter_node, context)


def _render_query(filter_node: FilterNodeIr | None, drill_down: FilterNodeIr | None, protocol: bool, context: Context) -> Doc | None:
    """OSE-3: an ordinary row query is the bare tree; a bucket request wraps its conjuncts in `bool.filter`."""
    if not protocol:
        return None if filter_node is None else _node(filter_node, context)
    clauses: list[Any] = []

    def conjuncts(tree: FilterNodeIr, inner: Context) -> None:
        if tree["type"] == "and":
            clauses.extend(_node(child, inner) for child in tree["nodes"])
        else:
            clauses.append(_node(tree, inner))

    if drill_down is not None:
        conjuncts(drill_down, replace(context, group_key_match=True))
    if filter_node is not None:
        conjuncts(filter_node, context)
    return {"bool": {"filter": clauses}} if clauses else None


def _sort_clauses(request: SearchRequest, context: Context) -> list[Any]:
    items = [SortKey(field=item["field"], direction=item["direction"], nulls=item["nullsPosition"]) for item in (request.sort or [])]
    clauses: list[Any] = []
    for key in effective_sort(items, request.schema):
        target = _resolve(key.field, context)
        mode = ordering_case_sensitivity(target.config, False, key.appended)
        clauses.append({_ordering_target(target, mode, key.field, "sort key"): {"order": key.direction, "missing": "_last" if key.nulls == "last" else "_first"}})
    return clauses


def _is_word_character(character: str) -> bool:
    return character.isascii() and (character.isalnum() or character == "_")


def _require_output_name(aggregation: AggregationIr) -> str:
    name = output_name(aggregation)
    legal = name != "" and not name[0].isdigit() and all(_is_word_character(c) for c in name)
    if not aggregation.get("alias") and not legal:
        raise _failure(
            f"The default output name '{name[:64]}' for the '{aggregation['func']}' of '{aggregation['field'][:64]}' is not a legal aggregation name: "
            "send an explicit alias (AG Grid's ColumnVO.id) for this column."
        )
    return name


def _require_aggregation_name(col_id: str, role: str) -> str:
    if any(c in ("[", "]", ">") for c in col_id):
        raise _failure(
            f"The column '{col_id[:64]}' names {role}'s aggregation, but '[', ']' and '>' are reserved by the buckets_path syntax and both engines reject an aggregation name containing them."
        )
    return col_id


def _metrics(aggregations: list[AggregationIr], context: Context) -> Doc:
    aggs: Doc = {}
    for aggregation in aggregations:
        output = _require_output_name(aggregation)
        if output in aggs:
            raise _failure(f"Two aggregations resolve to the output name '{output[:64]}': an aggregation container is a JSON object, so the second would silently replace the first.")
        aggs[output] = {_AGGREGATION[aggregation["func"]]: {"field": _resolve(aggregation["field"], context).raw}}
    return aggs


def _group_field_target(group_column: str, context: Context) -> str:
    target = _resolve(group_column, context)
    return target.keyword if target.config.type == "string" else target.raw


def _bucket_order(group_column: str, aggregations: list[AggregationIr], request: SearchRequest) -> str:
    items = [SortKey(field=item["field"], direction=item["direction"], nulls=item["nullsPosition"]) for item in (request.sort or [])]
    keys = grouped_sort(items, group_column, [column_id(aggregation) for aggregation in aggregations])
    for key in keys:
        if key.field == group_column:
            continue
        if any(column_id(a) == key.field for a in aggregations):
            raise _failure(
                f"The grouped level on '{group_column[:64]}' is ordered by the aggregate '{key.field[:64]}', which a composite aggregation cannot express (OSE-11(c)): "
                "a bucket_sort would only reorder one page of group-key order."
            )
        raise _failure(f"A grouped query can be ordered only by its group column ('{group_column[:64]}'), but the request sorts on '{key.field[:64]}'.")
    if len(keys) != 1:
        raise _failure(f"The grouped level on '{group_column[:64]}' resolves to {len(keys)} ordering keys on that one column: a composite source carries a single order.")
    return keys[0].direction


def _bucket_window(page: PageIr | None) -> int:
    if page is None or page["mode"] == "none":
        raise _failure("A grouped level was asked for an unpaginated page, but a composite aggregation always returns at most `size` buckets.")
    if page["startRow"] != 0:
        raise _failure(
            f"A grouped level was asked for rows {page['startRow']}..{page['endRow']}, but a composite aggregation has no offset: "
            "it pages forward with an after key that the execution adapter carries."
        )
    return int(page["endRow"] - page["startRow"])


def _grouped_aggregations(group_column: str, aggregations: list[AggregationIr], request: SearchRequest, context: Context) -> Doc:
    direction = _bucket_order(group_column, aggregations, request)
    source: Doc = {"field": _group_field_target(group_column, context), "missing_bucket": True}
    if direction == "desc":
        source["order"] = "desc"
    level: Doc = {"composite": {"size": _bucket_window(request.page), "sources": [{group_column: {"terms": source}}]}}
    children = _metrics(aggregations, context)
    if children:
        level["aggs"] = children
    return {_require_aggregation_name(group_column, "the grouped level"): level}


def _body_of(request: SearchRequest) -> Doc:
    context = Context(request.schema)
    plan = resolve_grouping(request.group, request.aggregations)
    query = _render_query(request.filter, None if plan is None else plan.drill_down, plan is not None, context)
    if plan is not None and plan.group_column is not None:
        body: Doc = {} if query is None else {"query": query}
        body["size"] = 0
        body["aggs"] = _grouped_aggregations(plan.group_column, plan.aggregations, request, context)
        return body
    body = {"query": query if query is not None else {"match_all": {}}, "sort": _sort_clauses(request, context)}
    page = request.page
    if page is not None and page["mode"] == "range":
        body["from"] = page["startRow"]
        body["size"] = page["endRow"] - page["startRow"]
    return body


def _require_positive_limit(limit: int | None) -> None:
    if limit is not None and limit <= 0:
        raise _failure(f"maxQueryTimeMs must be positive when set, not {limit} (TL-4).")


def build(request: SearchRequest) -> Doc:
    """The page query. TL-3: an unpaginated request never carries the time limit."""
    _require_positive_limit(request.max_query_time_ms)
    body = _body_of(request)
    if (request.page or {"mode": "none"})["mode"] == "none" or request.max_query_time_ms is None:
        return body
    return {**body, "timeoutMs": request.max_query_time_ms}


def build_count(request: SearchRequest) -> Doc:
    """CNT-1 to CNT-8: size zero and no sort; at a grouped level, a cardinality and a missing count over the group field."""
    _require_positive_limit(request.max_query_time_ms)
    body = _body_of(replace(request, page={"mode": "range", "startRow": 0, "endRow": 1}, sort=None))
    counted: Doc = {} if "query" not in body else {"query": body["query"]}
    counted["size"] = 0
    if request.max_query_time_ms is not None:
        counted["timeoutMs"] = request.max_query_time_ms
    plan = resolve_grouping(request.group, request.aggregations)
    if plan is None or plan.group_column is None:
        return counted
    field = _group_field_target(plan.group_column, Context(request.schema))
    return {**counted, "aggs": {"bucket_count": {"cardinality": {"field": field}}, "missing_group_values": {"missing": {"field": field}}}}


@dataclass(frozen=True)
class SearchSetValuesRequest:
    schema: GridSchema
    col_id: str
    filter: FilterNodeIr | None
    search_prefix: str | None
    row_limit: int
    max_query_time_ms: int | None = None


def _same_predicate(candidate: FilterNodeIr, col_id: str, prefix: str) -> bool:
    value = candidate.get("value")
    return (
        candidate["type"] == "comparison"
        and candidate["field"] == col_id
        and candidate["op"] == "startsWith"
        and value is not None
        and value["type"] == "string"
        and value["value"] == prefix
    )


def _remove_first(tree: FilterNodeIr | None, col_id: str, prefix: str, removed: list[bool]) -> FilterNodeIr | None:
    """GRP-6(c): the prefix predicate is the terms aggregation's `include`, so the first copy of it is removed from the filter."""
    if tree is None:
        return None
    if tree["type"] == "comparison":
        if not removed[0] and _same_predicate(tree, col_id, prefix):
            removed[0] = True
            return None
        return tree
    if tree["type"] == "not":
        inner = _remove_first(tree["node"], col_id, prefix, removed)
        return None if inner is None else {"type": "not", "node": inner}
    kept = [child for child in (_remove_first(child, col_id, prefix, removed) for child in tree["nodes"]) if child is not None]
    if not kept:
        return None
    return kept[0] if len(kept) == 1 else {"type": tree["type"], "nodes": kept}


def build_set_values(request: SearchSetValuesRequest) -> Doc:
    """GRP-6: a `terms` aggregation over the column's keyword, ordered by key, capped, with the search prefix as its `include`."""
    _require_positive_limit(request.max_query_time_ms)
    if request.row_limit <= 0:
        raise _failure(f"A set-values row limit must be positive, not {request.row_limit}.")
    context = Context(request.schema)
    target = _resolve(request.col_id, context)
    if target.config.type != "string":
        raise _failure(
            f"Set-filter values are resolved for field '{request.col_id[:64]}', declared '{target.config.type}': a terms aggregation's include is a term-level regex, "
            "so this path is for a string column only."
        )
    terms: Doc = {"field": target.keyword, "size": request.row_limit}
    filter_node = request.filter
    if request.search_prefix is not None:
        terms["include"] = escape_search_regex(request.search_prefix) + ".*"
        removed = [False]
        filter_node = _remove_first(request.filter, request.col_id, request.search_prefix, removed)
        if not removed[0]:
            raise _failure(
                f"The search prefix on '{request.col_id[:64]}' compiles to the terms aggregation's include, so its predicate must appear in the filter the pipeline produced: "
                "pass that filter unmodified."
            )
    terms["order"] = {"_key": "asc"}
    query = _render_query(filter_node, None, True, context)
    body: Doc = {} if query is None else {"query": query}
    body["size"] = 0
    body["aggs"] = {_require_aggregation_name(request.col_id, "the distinct-values"): {"terms": terms}}
    return body if request.max_query_time_ms is None else {**body, "timeoutMs": request.max_query_time_ms}


def to_artifact(query: Doc) -> Doc:
    """The artifact body, members in the C# order (query, sort, from, size, aggs, timeout); the engines compare them as unordered maps (OSE-0)."""
    artifact: Doc = {}
    for key in ("query", "sort", "from", "size", "aggs"):
        if key in query:
            artifact[key] = query[key]
    if "timeoutMs" in query:
        artifact["timeout"] = f"{query['timeoutMs']}ms"
    return artifact
