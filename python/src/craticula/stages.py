from __future__ import annotations

import re
from dataclasses import dataclass

from .agrid.dates import is_iso_instant, valid_calendar
from .agrid.filter_node import read_filter_node
from .agrid.filters import merge_filters
from .agrid.groups import AUTO_GROUP_COLUMN
from .agrid.request import ExportSpecIr, ParsedSetValues, ParseOptions, parse_request, parse_set_values
from .agrid.values import is_record
from .errors import ALLOWLIST, INVALID_REQUEST, LIMIT_EXCEEDED, RESOURCE_LIMITS, TYPE_COERCION, UNKNOWN_FIELD, CompileError, RejectionReason
from .ir import AggregationIr, FilterNodeIr, GroupSpecIr, Ir, PageIr, TypedValueIr, drill_down_of
from .limits import DEFAULT_LIMITS, Limits
from .schema import GridSchema, check_columns, parse_schema

#: The stages between parsing and a compiler, in the order of `spec/conformance-runner.md` §3: the allowlist (SC-1, SC-2), the limits
#: (SEC-3) and the coercion (SEM-5). Coercion and parsing errors raised while the request is read come first, as they do in the C# library.
Node = FilterNodeIr
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_DECIMAL = re.compile(r"-?\d+(\.\d+)?", re.ASCII)
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})", re.ASCII)
_INTEGER = re.compile(r"[+-]?\d+", re.ASCII)
_NUMBER_SPACE = "\t\n\v\f\r "
#: The characters .NET's boolean parsing skips (more than its number parsing does).
_BOOLEAN_SPACE = _NUMBER_SPACE + "\u0000\u0085                 　"
_DOUBLE_CHARACTERS = frozenset("0123456789.eE+-")
_SAFE = 9_007_199_254_740_991


@dataclass(frozen=True)
class Refusal:
    reason: RejectionReason
    message: str


def _allowlist_error(refusals: list[Refusal]) -> CompileError | None:
    if not refusals:
        return None
    return CompileError(UNKNOWN_FIELD, refusals[0].message, ALLOWLIST, refusals[0].reason)


def _structural_columns(schema: GridSchema, group: GroupSpecIr | None, aggregations: list[AggregationIr] | None, set_values_col_id: str | None = None) -> None:
    refusals: list[Refusal] = []
    if set_values_col_id is not None:
        field = schema.fields.get(set_values_col_id)
        if field is None:
            refusals.append(Refusal("unknown-field", f"'{set_values_col_id[:64]}' (setValuesRequest.colId) is not a declared field."))
        elif not field.filterable:
            refusals.append(Refusal("field-not-filterable", f"'{set_values_col_id[:64]}' (setValuesRequest.colId) is declared filterable: false."))
    consumed = 0 if group is None else len(group["groupKeys"])
    for i, col_id in enumerate([] if group is None else group["groupCols"]):
        field = schema.fields.get(col_id)
        if field is None:
            refusals.append(Refusal("unknown-field", f"'{col_id[:64]}' (rowGroupCols) is not a declared field."))
            continue
        if not field.groupable:
            refusals.append(Refusal("unknown-field", f"'{col_id[:64]}' (rowGroupCols) is declared groupable: false."))
        # A consumed key becomes a drill-down predicate, so it is held to the filterable flag; an unconsumed group column is not.
        if i < consumed and not field.filterable:
            refusals.append(Refusal("field-not-filterable", f"'{col_id[:64]}' (rowGroupCols) is a drill-down key and is declared filterable: false."))
    for aggregation in aggregations or []:
        field = schema.fields.get(aggregation["field"])
        if field is None:
            refusals.append(Refusal("unknown-field", f"'{aggregation['field'][:64]}' (valueCols) is not a declared field."))
        elif aggregation["func"] not in field.aggregatable:
            refusals.append(Refusal("unknown-field", f"'{aggregation['field'][:64]}' (valueCols): '{aggregation['func']}' is not in its declared aggregatable set."))
    error = _allowlist_error(refusals)
    if error is not None:
        raise error


def _fields_of(node: Node | None, into: set[str] | None = None) -> set[str]:
    found = set() if into is None else into
    if node is None:
        return found
    if node["type"] == "comparison":
        found.add(node["field"])
    elif node["type"] == "not":
        _fields_of(node["node"], found)
    else:
        for child in node["nodes"]:
            _fields_of(child, found)
    return found


def _strip(node: Node | None, fields: set[str]) -> Node | None:
    if node is None or not fields:
        return node
    if node["type"] == "comparison":
        return None if node["field"] in fields else node
    if node["type"] == "not":
        inner = _strip(node["node"], fields)
        return None if inner is None else {"type": "not", "node": inner}
    kept = [child for child in (_strip(c, fields) for c in node["nodes"]) if child is not None]
    if not kept:
        return None
    return kept[0] if len(kept) == 1 else {"type": node["type"], "nodes": kept}


def _allowlist_filter(node: Node | None, schema: GridSchema) -> Node | None:
    """SC-1 and SC-2 over the filter: refused in strict mode, stripped in lenient mode."""
    refusals: list[Refusal] = []
    stripped: set[str] = set()
    for col_id in _fields_of(node):
        field = schema.fields.get(col_id)
        if field is None:
            refusals.append(Refusal("unknown-field", f"The column '{col_id[:64]}' is not a declared field of the schema."))
        elif not field.filterable:
            refusals.append(Refusal("field-not-filterable", f"The column '{col_id[:64]}' is declared filterable: false."))
        else:
            continue
        stripped.add(col_id)
    if schema.mode != "lenient":
        error = _allowlist_error(refusals)
        if error is not None:
            raise error
    return _strip(node, stripped)


def _both(a: Node | None, b: Node | None) -> Node | None:
    if a is None:
        return b
    if b is None:
        return a
    return {"type": "and", "nodes": [a, b]}


def _limit_error(reason: RejectionReason, message: str) -> CompileError:
    return CompileError(LIMIT_EXCEEDED, message, RESOURCE_LIMITS, reason)


def _measure(node: Node, limits: Limits, in_values: list[int]) -> tuple[int, int]:
    """(depth, leaves) of a filter tree; records the first set condition larger than the limit."""
    if node["type"] == "comparison":
        values = node.get("values")
        if values is not None and len(values) > limits.max_in_values and not in_values:
            in_values.append(len(values))
        return 1, 1
    children = [node["node"]] if node["type"] == "not" else node["nodes"]
    depth = 0
    leaves = 0
    for child in children:
        child_depth, child_leaves = _measure(child, limits, in_values)
        depth = max(depth, child_depth)
        leaves += child_leaves
    return depth + 1, leaves


def _check_limits(node: Node | None, page: PageIr, limits: Limits) -> None:
    """SEC-3 over the whole predicate, drill-down included: the first limit broken is the one reported."""
    in_values: list[int] = []
    depth, leaves = (0, 0) if node is None else _measure(node, limits, in_values)
    if in_values:
        raise _limit_error("max-in-values-exceeded", f"A set condition has {in_values[0]} values; the limit is {limits.max_in_values}.")
    if depth > limits.max_depth:
        raise _limit_error("max-depth-exceeded", f"The filter tree is {depth} levels deep; the limit is {limits.max_depth}.")
    if leaves > limits.max_leaves:
        raise _limit_error("max-leaves-exceeded", f"The filter has {leaves} conditions; the limit is {limits.max_leaves}.")
    if page["mode"] == "range" and page["endRow"] - page["startRow"] > limits.max_page_size:
        raise _limit_error("max-page-size-exceeded", f"A page of {page['endRow'] - page['startRow']} rows is above the limit of {limits.max_page_size}.")


def _uncoercible(field: str, declared: str, value: TypedValueIr) -> CompileError:
    shown = str(value["value"])[:64] if "value" in value else "null"
    return CompileError(INVALID_REQUEST, f"The value '{shown}' of '{field[:64]}' cannot be read as {declared}.", TYPE_COERCION, "uncoercible-value")


def _trim(raw: str, space: str) -> str:
    """Trims the characters .NET's number or boolean parsing skips, which are fewer than Python's `strip()` removes."""
    start, end = 0, len(raw)
    while start < end and raw[start] in space:
        start += 1
    while end > start and raw[end - 1] in space:
        end -= 1
    return raw[start:end]


_INT64_DIGITS = 20  # sign and 19 digits; a longer text is out of range without converting it (int() refuses more than 4,300 digits)


def _parse_int64(text: str) -> TypedValueIr | None:
    if len(text) > _INT64_DIGITS or _INTEGER.fullmatch(text) is None:
        return None
    big = int(text)
    if not _INT64_MIN <= big <= _INT64_MAX:
        return None
    return {"type": "int64", "value": big if abs(big) <= _SAFE else str(big)}


def _parse_double(text: str) -> TypedValueIr | None:
    if text == "" or any(character not in _DOUBLE_CHARACTERS for character in text):
        return None
    try:
        parsed = float(text)
    except ValueError:
        return None
    return {"type": "double", "value": parsed} if parsed == parsed and abs(parsed) != float("inf") else None


def _parse_text(raw: str, declared: str) -> TypedValueIr | None:
    text = _trim(raw, _BOOLEAN_SPACE if declared == "boolean" else _NUMBER_SPACE)
    if declared == "int64":
        return _parse_int64(text)
    if declared == "decimal":
        return {"type": "decimal", "value": raw} if _DECIMAL.fullmatch(raw) is not None and len(raw) <= 128 else None
    if declared == "double":
        return _parse_double(text)
    if declared == "boolean":
        lower = text.lower()
        return {"type": "boolean", "value": lower == "true"} if lower in ("true", "false") else None
    if declared == "date":
        match = _DATE.fullmatch(raw)
        return {"type": "date", "value": raw} if match is not None and valid_calendar(int(match.group(1)), int(match.group(2)), int(match.group(3))) else None
    if declared == "datetime":
        return {"type": "datetime", "value": raw, "zone": "UTC"} if is_iso_instant(raw) else None
    return None


def _coerce_value(value: TypedValueIr, field: str, declared: str) -> TypedValueIr:
    if value["type"] == "null" or value["type"] == declared:
        return value
    if value["type"] == "string":
        parsed = _parse_text(value["value"], declared)
        if parsed is not None:
            return parsed
    raise _uncoercible(field, declared, value)


def _coerce(node: Node, schema: GridSchema) -> Node:
    if node["type"] == "not":
        return {"type": "not", "node": _coerce(node["node"], schema)}
    if node["type"] != "comparison":
        return {"type": node["type"], "nodes": [_coerce(child, schema) for child in node["nodes"]]}
    declared = schema.fields[node["field"]].type
    coerced: Node = dict(node)
    for member in ("value", "from", "to"):
        if member in node:
            coerced[member] = _coerce_value(node[member], node["field"], declared)
    if "values" in node:
        coerced["values"] = [_coerce_value(item, node["field"], declared) for item in node["values"]]
    return coerced


def _check_declared_types(node: Node | None, schema: GridSchema) -> None:
    """A group key is already typed on the wire: it must match its column's declared type exactly, and is never repaired."""
    if node is None:
        return
    if node["type"] == "comparison":
        declared = schema.fields[node["field"]].type
        for value in [node.get("value"), node.get("from"), node.get("to"), *(node.get("values") or [])]:
            if value is not None and value["type"] != "null" and value["type"] != declared:
                raise _uncoercible(node["field"], declared, value)
    elif node["type"] == "not":
        _check_declared_types(node["node"], schema)
    else:
        for child in node["nodes"]:
            _check_declared_types(child, schema)


def inject_static_filter(node: Node | None, schema: GridSchema) -> Node | None:
    """SC-5: the schema's static filter, ANDed with the request's filter after the request's own stages. A request cannot remove it."""
    if schema.static_filter is None:
        return node
    fixed = read_filter_node(schema.static_filter)
    return fixed if node is None else {"type": "and", "nodes": [node, fixed]}


def process_row(ir: Ir, schema: GridSchema, limits: Limits = DEFAULT_LIMITS) -> Ir:
    """A row request after the allowlist, the limits and the coercion: the IR with its filter checked and typed."""
    _structural_columns(schema, ir.get("group"), ir.get("aggregations"))
    allowed = _allowlist_filter(ir.get("filter"), schema)
    drill_down = drill_down_of(ir.get("group"))
    _check_limits(_both(drill_down, allowed), ir["page"], limits)
    coerced = None if allowed is None else _coerce(allowed, schema)
    _check_declared_types(drill_down, schema)
    node = inject_static_filter(coerced, schema)
    result: Ir = {key: value for key, value in ir.items() if key != "filter"}
    if node is not None:
        result = {"filter": node, **result}
    return result


@dataclass(frozen=True)
class ProcessedSetValues:
    filter: Node | None
    row_limit: int


def process_set_values(parsed: ParsedSetValues, schema: GridSchema, limits: Limits = DEFAULT_LIMITS) -> ProcessedSetValues:
    """BM-3 and GRP-6: the filter of a distinct-values query and the cap it compiles with."""
    spec = parsed.set_values
    _structural_columns(schema, None, None, spec.col_id)
    scoped = _strip(merge_filters(parsed.native_filter, parsed.custom_filters), {spec.col_id})
    prefix: Node | None = None
    if spec.search_prefix is not None:
        field = schema.fields[spec.col_id]
        if field.type != "string":
            raise _uncoercible(spec.col_id, field.type, {"type": "string", "value": spec.search_prefix})
        prefix = {"type": "comparison", "field": spec.col_id, "op": "startsWith", "value": {"type": "string", "value": spec.search_prefix}}
    allowed = _allowlist_filter(_both(scoped, prefix), schema)
    _check_limits(allowed, {"mode": "none"}, limits)
    node = inject_static_filter(None if allowed is None else _coerce(allowed, schema), schema)
    row_limit = min(spec.limit or limits.default_set_values_results, limits.max_set_values_results)
    return ProcessedSetValues(filter=node, row_limit=row_limit)


@dataclass(frozen=True)
class PreparedRow:
    schema: GridSchema
    ir: Ir
    export: ExportSpecIr | None = None


def prepare_row(schema_value: object, request_value: object, options: ParseOptions | None = None, count_mode: bool = False) -> PreparedRow:
    """A row request through every stage before a compiler: the schema, the parse, the allowlist over the sort columns, then `process_row`.

    Count mode (CNT-8) ignores the sort and takes the unpaginated page.
    """
    schema = parse_schema(schema_value)
    parsed = parse_request(request_value, schema, options)
    # A grouped level sorts by its group column or an aggregate's id (GRP-4): the compiler resolves those, so only the `sortable` flag is checked there.
    ir = parsed.ir
    if not count_mode and "sort" in ir:
        kept = set(check_columns(schema, [item["field"] for item in ir["sort"]], "sort" if "group" not in ir else "sortLevel"))
        remaining = [item for item in ir["sort"] if item["field"] in kept]
        ir = {key: value for key, value in ir.items() if key != "sort"}
        if remaining:
            ir["sort"] = remaining
    staged: Ir = {**ir, "page": {"mode": "none"}} if count_mode else ir
    return PreparedRow(schema=schema, ir=process_row(staged, schema), export=parsed.export)


@dataclass(frozen=True)
class PreparedSetValues:
    schema: GridSchema
    col_id: str
    filter: Node | None
    row_limit: int
    search_prefix: str | None


def prepare_set_values(schema_value: object, request_value: object, options: ParseOptions | None = None) -> PreparedSetValues | None:
    """A set-values request (BM-3) through the same stages, or None when the request is a row request."""
    if not is_record(request_value) or request_value.get("setValuesRequest") is None:
        return None
    schema = parse_schema(schema_value)
    parsed = parse_set_values(request_value, schema, options)
    processed = process_set_values(parsed, schema)
    return PreparedSetValues(schema=schema, col_id=parsed.set_values.col_id, filter=processed.filter, row_limit=processed.row_limit, search_prefix=parsed.set_values.search_prefix)


def require_declared_sort_columns(schema: GridSchema, request_value: object) -> None:
    """The host's allowlist over every sort colId (`conformance-runner.md` §3) for a rejection request, read from the raw request before it is parsed.

    An undeclared column is refused in every schema mode and in count mode, and an auto group column is not a schema field. A compile
    request is not held to it: count mode ignores the sort (`count-mode/011`).
    """
    sort_model = request_value.get("sortModel") if is_record(request_value) else None
    if not isinstance(sort_model, list):
        return
    for entry in sort_model:
        col_id = entry.get("colId") if is_record(entry) else None
        if isinstance(col_id, str) and 0 < len(col_id) <= 256 and not col_id.startswith(AUTO_GROUP_COLUMN) and col_id not in schema.fields:
            raise CompileError(UNKNOWN_FIELD, f"The sort column '{col_id[:64]}' is not a declared field of the schema.", ALLOWLIST, "unknown-field")




def check_request(schema_value: object, request_value: object, options: ParseOptions | None = None, count_mode: bool = False) -> None:
    """The same stages for any request, row or set-values: it either returns or raises the refusal."""
    if is_record(request_value) and request_value.get("setValuesRequest") is not None:
        require_declared_sort_columns(parse_schema(schema_value), request_value)
        prepare_set_values(schema_value, request_value, options)
        return
    require_declared_sort_columns(parse_schema(schema_value), request_value)
    prepare_row(schema_value, request_value, options, count_mode)
