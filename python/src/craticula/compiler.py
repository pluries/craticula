from __future__ import annotations

from dataclasses import dataclass

from .errors import INVALID_REQUEST, INVALID_SCHEMA, LIMIT_EXCEEDED, UNKNOWN_FIELD, UNSUPPORTED, CompileError
from .postgres import Parameter, ParameterBag, quote_identifier, render_paging, render_sort_key
from .schema import GridSchema, parse_schema
from .sort import Direction, SortKey, default_nulls, effective_sort

#: PG-1: the page a row request gets when it sends no window.
DEFAULT_PAGE_SIZE = 100
#: SEC-3: the largest page a request may ask for.
MAX_PAGE_SIZE = 1000
#: The window members are 32-bit integers, as the C# reader takes them.
INT32_MIN, INT32_MAX = -(2**31), 2**31 - 1

_UNSUPPORTED_MEMBERS = (
    ("filterModel", "filters"),
    ("customFilters", "custom filters"),
    ("rowGroupCols", "grouping"),
    ("valueCols", "aggregation"),
    ("pivotCols", "pivoting"),
    ("groupKeys", "group drill-down"),
    ("setValuesRequest", "set-values requests"),
    ("requestContext", "request context"),
)


@dataclass(frozen=True)
class Artifact:
    sql: str
    params: list[Parameter]
    dialect: str = "postgres"

    def to_json_value(self) -> dict[str, object]:
        """The artifact as the runner compares it: dialect, sql, params, in that order."""
        return {"dialect": self.dialect, "sql": self.sql, "params": self.params}


def _is_empty(value: object) -> bool:
    return value is None or (isinstance(value, (list, dict)) and len(value) == 0)


def _refuse_unsupported(request: dict[str, object]) -> None:
    for member, what in _UNSUPPORTED_MEMBERS:
        if not _is_empty(request.get(member)):
            raise CompileError(UNSUPPORTED, f"This driver compiles sorting and paging only; {what} ({member}) are not supported.")
    if request.get("pivotMode") is True:
        raise CompileError(UNSUPPORTED, "This driver compiles sorting and paging only; pivot mode is not supported.")
    if request.get("ignorePageLimit") is True:
        raise CompileError(LIMIT_EXCEEDED, "ignorePageLimit asks for every row; an unbounded page is not allowed (PG-3).")


def _int32(value: object) -> int | None:
    """A JSON integer within 32 bits, or None. A boolean is not a number, and `1.0` or `1e1` is not an integer (its text would change)."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if INT32_MIN <= value <= INT32_MAX else None


def _read_sort(request: dict[str, object], schema: GridSchema) -> list[SortKey]:
    raw = request.get("sortModel")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise CompileError(INVALID_REQUEST, "sortModel must be an array.")
    items: list[SortKey] = []
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("colId"), str):
            raise CompileError(INVALID_REQUEST, "Each sortModel entry must be an object with a string colId.")
        direction = entry.get("sort")
        if direction != "asc" and direction != "desc":
            raise CompileError(INVALID_REQUEST, "A sortModel entry's sort must be 'asc' or 'desc'.")
        col_id: str = entry["colId"]
        field = schema.fields.get(col_id)
        if field is None or not field.sortable:
            raise CompileError(UNKNOWN_FIELD, f"The sort column '{col_id}' is not a declared, sortable field of the schema.")
        typed: Direction = direction
        items.append(SortKey(field=col_id, direction=typed, nulls=default_nulls(typed)))
    return items


def _read_window(request: dict[str, object]) -> tuple[int, int]:
    start, end = request.get("startRow"), request.get("endRow")
    if start is None and end is None:
        return DEFAULT_PAGE_SIZE, 0
    first, last = _int32(start), _int32(end)
    if first is None or last is None or first < 0 or last <= first:
        raise CompileError(INVALID_REQUEST, "startRow and endRow must be whole numbers with 0 <= startRow < endRow.")
    limit = last - first
    if limit > MAX_PAGE_SIZE:
        raise CompileError(LIMIT_EXCEEDED, f"A page of {limit} rows is above the limit of {MAX_PAGE_SIZE}.")
    return limit, first


def _export_projection(schema: GridSchema) -> str:
    """EXP-1(b), the default projection: the exportable fields in schema order, aliased to their colId where the column differs."""
    columns = []
    for col_id, field in schema.fields.items():
        if not field.exportable:
            continue
        column = quote_identifier(field.column)
        columns.append(column if field.column == col_id else f"{column} AS {quote_identifier(col_id)}")
    if not columns:
        raise CompileError(INVALID_SCHEMA, "The schema declares no exportable field.")
    return ", ".join(columns)


def _read_export(request: dict[str, object]) -> tuple[bool, object]:
    """EXP-1: `exportFormat` is `csv` or `tsv`; `exportScope` (default `all`) and `exportColumns` need a format on the same request."""
    export_format = request.get("exportFormat")
    scope = request.get("exportScope")
    columns = request.get("exportColumns")
    if export_format is None:
        if scope is not None or columns is not None:
            raise CompileError(INVALID_REQUEST, "'exportScope' and 'exportColumns' need an 'exportFormat' (\"csv\" or \"tsv\") on the same request.")
        return False, None
    if export_format != "csv" and export_format != "tsv":
        raise CompileError(INVALID_REQUEST, "'exportFormat' must be \"csv\" or \"tsv\".")
    if scope is None:
        scope = "all"
    if scope != "all" and scope != "page":
        raise CompileError(INVALID_REQUEST, "An export request needs exportScope 'all' or 'page'.")
    if isinstance(columns, list) and len(columns) == 0:
        raise CompileError(INVALID_REQUEST, "'exportColumns' is present but empty: omit it for the default projection.")
    if columns is not None:
        raise CompileError(UNSUPPORTED, "This driver exports the default column list only; exportColumns is not supported.")
    return True, scope


def compile_request(schema_value: object, request_value: object) -> Artifact:
    """Compiles a sort-and-page AG Grid request against a GridSchema to a PostgreSQL query with bound parameters."""
    schema = parse_schema(schema_value)
    if not isinstance(request_value, dict):
        raise CompileError(INVALID_REQUEST, "The request must be a JSON object.")
    _refuse_unsupported(request_value)
    is_export, scope = _read_export(request_value)

    keys = effective_sort(_read_sort(request_value, schema), schema)
    rendered = []
    for key in keys:
        field = schema.fields[key.field]
        insensitive = not key.appended and field.type == "string" and not field.case_sensitive
        rendered.append(render_sort_key(quote_identifier(field.column), key.direction, key.nulls, insensitive))

    parameters = ParameterBag()
    projection = _export_projection(schema) if is_export else "*"
    sql = f"SELECT {projection} FROM {quote_identifier(schema.source)} ORDER BY {', '.join(rendered)}"
    limit, offset = _read_window(request_value)
    if not (is_export and scope == "all"):
        sql += " " + render_paging(limit, offset, parameters)
    return Artifact(sql=sql, params=parameters.values)
