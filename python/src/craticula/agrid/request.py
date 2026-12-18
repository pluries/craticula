from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from ..errors import INVALID_REQUEST, CompileError
from ..ir import FilterNodeIr, GroupSpecIr, Ir, PageIr, SortItemIr
from ..schema import Field, FieldFormat, GridSchema
from .dates import resolve_zone
from .filter_node import read_filter_node
from .filters import DateContext, merge_filters, parse_filter_model
from .groups import AUTO_GROUP_COLUMN, ColumnVo, parse_groups, resolve_auto_column
from .values import Obj, is_record, malformed, required_string, whole_number

INT32_MAX = 2_147_483_647


@dataclass(frozen=True)
class ParseOptions:
    """Harness and host settings that are not part of the wire request (`spec/conformance-runner.md` §3)."""

    #: PG-1: the rows of the page a request without a window gets. Default 100.
    default_page_size: int | None = None
    #: PG-3: whether `ignorePageLimit` may ask for every row. Default false.
    allow_unbounded_rows: bool = False
    #: The clock a date preset reads, injected by the host or the harness (`requestContext.now`). Read only when a preset appears.
    now: Callable[[], datetime] | None = None
    #: SEM-4: the zone used when the request names none. Default UTC.
    default_zone: str | None = None
    #: The first day of the week for week presets, 0 = Sunday. Default 1 = Monday.
    first_day_of_week: int | None = None


@dataclass(frozen=True)
class ExportColumnIr:
    col_id: str
    #: EXP-1(b): the header from the wire, else the schema label, else the colId.
    header: str
    #: EXP-5: the field's own format, carried here because the writer is handed nothing else per field.
    format: FieldFormat | None = None


@dataclass(frozen=True)
class ExportSpecIr:
    format: str
    scope: str
    #: EXP-1(b): the colIds to write, the exportable fields in schema order.
    columns: list[str]
    column_specs: list[ExportColumnIr]


@dataclass(frozen=True)
class SetValuesSpecIr:
    col_id: str
    search_prefix: str | None = None
    limit: int | None = None


@dataclass(frozen=True)
class ParsedSetValues:
    set_values: SetValuesSpecIr
    #: The envelope's own filter model. The own-field exclusion (GRP-6) belongs to the compiler, not the parser.
    native_filter: FilterNodeIr | None = None
    custom_filters: FilterNodeIr | None = None


@dataclass(frozen=True)
class ParsedRequest:
    ir: Ir
    export: ExportSpecIr | None = None


def _read_optional_int(root: Obj, name: str) -> int | None:
    value = root.get(name)
    if value is None:
        return None
    whole = whole_number(value)
    if whole is None or whole > INT32_MAX or whole < -INT32_MAX - 1:
        raise malformed(f"'{name}' must be a whole number or null.")
    return whole


def _export_column(col_id: str, field: Field, wire_header: object) -> ExportColumnIr:
    header = wire_header if isinstance(wire_header, str) else (field.label or col_id)
    return ExportColumnIr(col_id=col_id, header=header, format=field.format)


def _parse_export_columns(raw: object, schema: GridSchema) -> list[ExportColumnIr]:
    if not isinstance(raw, list):
        raise malformed("'exportColumns' must be an array or null.")
    seen: set[str] = set()
    specs: list[ExportColumnIr] = []
    for entry in raw:
        if not is_record(entry):
            raise malformed("An 'exportColumns' entry must be an object.")
        col_id = required_string(entry, "colId", "exportColumns")
        field = schema.fields.get(col_id)
        if field is None:
            raise malformed(f"'exportColumns' names '{col_id[:64]}', which the GridSchema does not declare.")
        if not field.exportable:
            raise malformed(f"'exportColumns' names '{col_id[:64]}', which the GridSchema declares 'exportable: false'.")
        if col_id in seen:
            raise malformed(f"'exportColumns' names '{col_id[:64]}' more than once.")
        seen.add(col_id)
        specs.append(_export_column(col_id, field, entry.get("header")))
    if not specs:
        raise malformed("'exportColumns' is present but empty: omit it for the default projection.")
    return specs


def _parse_export(root: Obj, schema: GridSchema) -> ExportSpecIr | None:
    export_format = root.get("exportFormat")
    scope = root.get("exportScope")
    columns_raw = root.get("exportColumns")
    if export_format is None:
        if scope is None and columns_raw is None:
            return None
        raise malformed("'exportScope' and 'exportColumns' need an 'exportFormat' (\"csv\" or \"tsv\") on the same request.")
    if export_format != "csv" and export_format != "tsv":
        raise malformed("'exportFormat' must be \"csv\" or \"tsv\".")
    resolved_scope = "all" if scope is None else scope
    if resolved_scope != "all" and resolved_scope != "page":
        raise malformed("'exportScope' must be \"all\" or \"page\".")
    if columns_raw is not None:
        specs = _parse_export_columns(columns_raw, schema)
    else:
        specs = [_export_column(col_id, field, None) for col_id, field in schema.fields.items() if field.exportable]
    if not specs:
        raise malformed("The GridSchema declares no exportable field, so an export without 'exportColumns' has nothing to project.")
    return ExportSpecIr(format=export_format, scope=resolved_scope, columns=[spec.col_id for spec in specs], column_specs=specs)


def _parse_sort(root: Obj, group: GroupSpecIr | None, row_group_cols: list[ColumnVo]) -> list[SortItemIr]:
    raw = root.get("sortModel")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise malformed("'sortModel' must be an array.")
    items: list[SortItemIr] = []
    # AG Grid sends the display column together with the source columns it stands for: they are one key, and the later ones are dropped.
    coupled: set[str] = set()
    for entry in raw:
        if not is_record(entry):
            raise malformed("A 'sortModel' entry must be an object.")
        col_id = entry.get("colId")
        direction = entry.get("sort")
        if not isinstance(col_id, str) or not 0 < len(col_id) <= 256:
            raise malformed("A 'sortModel' entry needs a string 'colId' of 1 to 256 characters.")
        field = col_id
        if direction != "asc" and direction != "desc":
            raise malformed(f"The sortModel entry for '{field[:64]}' needs 'sort' to be 'asc' or 'desc'.")
        is_auto = field.startswith(AUTO_GROUP_COLUMN)
        if is_auto:
            resolution = resolve_auto_column(field, group, row_group_cols)
            if resolution is None:
                continue
            coupled.update(resolution[1])
            field = resolution[0]
        elif field in coupled:
            continue
        if is_auto and any(item["field"] == field for item in items):
            continue
        items.append({"field": field, "direction": direction, "nullsPosition": "last" if direction == "asc" else "first"})
    return items


def _parse_page(root: Obj, export_spec: ExportSpecIr | None, options: ParseOptions) -> PageIr:
    start_row = _read_optional_int(root, "startRow")
    end_row = _read_optional_int(root, "endRow")
    ignore = root.get("ignorePageLimit")
    if ignore is not None and not isinstance(ignore, bool):
        raise malformed("'ignorePageLimit' must be true or false.")
    if ignore is True and not options.allow_unbounded_rows:
        raise CompileError(INVALID_REQUEST, "'ignorePageLimit' asks for every row, and this host has not allowed that.")
    if (start_row is None) != (end_row is None):
        raise malformed("'startRow' and 'endRow' must both be present or both be null.")
    page: PageIr
    if start_row is not None and end_row is not None:
        if start_row < 0 or end_row <= start_row:
            raise malformed("The page window is empty or negative: it needs 0 <= startRow < endRow.")
        page = {"mode": "range", "startRow": start_row, "endRow": end_row}
    elif ignore is True:
        page = {"mode": "none"}
    else:
        size = 100 if options.default_page_size is None else options.default_page_size
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise ValueError("The default page size must be a positive integer.")
        page = {"mode": "range", "startRow": 0, "endRow": size}
    return {"mode": "none"} if export_spec is not None and export_spec.scope == "all" else page


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _date_context(root: Obj, options: ParseOptions) -> DateContext:
    context = root.get("requestContext")
    zone = options.default_zone or "UTC"
    if context is not None:
        if not is_record(context):
            raise malformed("'requestContext' must be a JSON object or null.")
        requested = context.get("zone")
        if requested is not None:
            if not isinstance(requested, str):
                raise malformed("'requestContext.zone' must be a string IANA time zone id.")
            zone = requested
    return DateContext(zone=resolve_zone(zone), now=options.now or _utc_now, first_day_of_week=1 if options.first_day_of_week is None else options.first_day_of_week)


def parse_request(value: object, schema: GridSchema, options: ParseOptions | None = None) -> ParsedRequest:
    """Reads an AG Grid server-side row request into the IR. Everything the parser cannot read is refused, never guessed."""
    options = options or ParseOptions()
    if not is_record(value):
        raise malformed("The AG Grid request must be a JSON object.")
    if value.get("setValuesRequest") is not None:
        raise malformed("'setValuesRequest' is the set-filter-values envelope, not a row request.")
    if value.get("pivotMode") is True:
        raise malformed("'pivotMode: true' is not supported.")
    pivot_cols = value.get("pivotCols")
    if isinstance(pivot_cols, list) and pivot_cols:
        raise malformed("A non-empty 'pivotCols' is not supported.")

    custom = value.get("customFilters")
    native = parse_filter_model(value, schema, _date_context(value, options))
    filter_node = merge_filters(native, None if custom is None else read_filter_node(custom))
    export_spec = _parse_export(value, schema)
    groups = parse_groups(value, export_spec is not None)
    sort = _parse_sort(value, groups.group, groups.row_group_cols)
    page = _parse_page(value, export_spec, options)
    ir: Ir = {}
    if filter_node is not None:
        ir["filter"] = filter_node
    if sort:
        ir["sort"] = sort
    if export_spec is None:
        if groups.group is not None:
            ir["group"] = groups.group
        if groups.aggregations is not None:
            ir["aggregations"] = groups.aggregations
    ir["page"] = page
    return ParsedRequest(ir=ir, export=export_spec)


def parse_set_values(value: object, schema: GridSchema, options: ParseOptions | None = None) -> ParsedSetValues:
    """BM-3's set-filter values request: a separate entry point with its own envelope, no page, no sort, no aggregation."""
    options = options or ParseOptions()
    if not is_record(value):
        raise malformed("The set-filter values request must be a JSON object.")
    envelope = value.get("setValuesRequest")
    if not is_record(envelope):
        raise malformed("A set-filter values request needs a 'setValuesRequest' object.")
    col_id = envelope.get("colId")
    if not isinstance(col_id, str) or not 0 < len(col_id) <= 256:
        raise malformed("'setValuesRequest.colId' is required and must be a string of 1 to 256 characters.")
    if "filterModel" not in envelope:
        raise malformed("'setValuesRequest.filterModel' is required: send {} when the grid has no other active filters.")
    prefix = envelope.get("searchPrefix")
    if prefix is not None and (not isinstance(prefix, str) or not 0 < len(prefix) <= 8192):
        raise malformed("'setValuesRequest.searchPrefix' must be a string of 1 to 8192 characters or null.")
    limit = _read_optional_int(envelope, "limit")
    if limit is not None and limit < 1:
        raise malformed("'setValuesRequest.limit' must be at least 1.")
    native = parse_filter_model(envelope, schema, _date_context(value, options))
    custom = envelope.get("customFilters")
    return ParsedSetValues(
        set_values=SetValuesSpecIr(col_id=col_id, search_prefix=prefix if isinstance(prefix, str) else None, limit=limit),
        native_filter=native,
        custom_filters=None if custom is None else read_filter_node(custom),
    )


