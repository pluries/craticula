from __future__ import annotations

from dataclasses import dataclass

from .agrid.request import ParseOptions
from .errors import UNKNOWN_FIELD, UNSUPPORTED, CompileError
from .ir import Ir
from .postgres import Parameter, ParameterBag, quote_identifier, render_paging, render_sort_key
from .schema import GridSchema
from .sort import Direction, Nulls, SortKey, effective_sort
from .stages import prepare_row


@dataclass(frozen=True)
class Artifact:
    sql: str
    params: list[Parameter]
    dialect: str = "postgres"

    def to_json_value(self) -> dict[str, object]:
        """The artifact as the runner compares it: dialect, sql, params, in that order."""
        return {"dialect": self.dialect, "sql": self.sql, "params": self.params}


def _refuse_unsupported(schema: GridSchema, ir: Ir) -> None:
    """The subset this compiler covers until the SQL compilers arrive: sorting and paging, on plain columns, with no filter or grouping."""
    for field in schema.fields.values():
        _ = field.column  # a field with no plain physical column cannot be compiled
    for member, what in (("filter", "filters"), ("group", "grouping"), ("aggregations", "aggregation")):
        if member in ir:
            raise CompileError(UNSUPPORTED, f"This driver compiles sorting and paging only; {what} are not supported.")


def _sort_keys(schema: GridSchema, ir: Ir) -> list[SortKey]:
    keys: list[SortKey] = []
    for item in ir.get("sort", []):
        field = schema.fields.get(item["field"])
        if field is None or not field.sortable:
            raise CompileError(UNKNOWN_FIELD, f"The sort column '{item['field'][:64]}' is not a declared, sortable field of the schema.")
        direction: Direction = item["direction"]
        nulls: Nulls = item["nullsPosition"]
        keys.append(SortKey(field=item["field"], direction=direction, nulls=nulls))
    return keys


def _export_projection(schema: GridSchema, columns: list[str]) -> str:
    """EXP-1(b): the export columns in their order, aliased to their colId where the physical column differs."""
    projected = []
    for col_id in columns:
        column = quote_identifier(schema.fields[col_id].column)
        projected.append(column if schema.fields[col_id].column == col_id else f"{column} AS {quote_identifier(col_id)}")
    return ", ".join(projected)


def compile_request(schema_value: object, request_value: object, options: ParseOptions | None = None) -> Artifact:
    """Compiles a sort-and-page AG Grid request against a GridSchema to a PostgreSQL query with bound parameters.

    The request goes through every stage first (parse, allowlist, limits, coercion); what the stages accept and this subset does not
    cover is refused as unsupported.
    """
    prepared = prepare_row(schema_value, request_value, options)
    schema, ir = prepared.schema, prepared.ir
    _refuse_unsupported(schema, ir)

    rendered = []
    for key in effective_sort(_sort_keys(schema, ir), schema):
        field = schema.fields[key.field]
        insensitive = not key.appended and field.type == "string" and not field.case_sensitive
        rendered.append(render_sort_key(quote_identifier(field.column), key.direction, key.nulls, insensitive))

    parameters = ParameterBag()
    projection = "*" if prepared.export is None else _export_projection(schema, prepared.export.columns)
    sql = f"SELECT {projection} FROM {quote_identifier(schema.source)} ORDER BY {', '.join(rendered)}"
    page = ir["page"]
    if page["mode"] == "range":
        sql += " " + render_paging(page["endRow"] - page["startRow"], page["startRow"], parameters)
    return Artifact(sql=sql, params=parameters.values)
