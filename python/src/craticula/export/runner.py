from __future__ import annotations

from typing import Any

from ..agrid.request import parse_request
from ..agrid.values import is_record, malformed
from ..jsonio import JsonFloat, NegativeZero
from ..schema import Field, parse_schema
from .csv import Row, write_csv_to_buffer
from .options import CsvColumn, CsvWriterError, resolve_options


def _decode(value: object, field: Field, col_id: str) -> Any:
    """Decodes a row-stream cell by the field's declared type, as an execution adapter would hand it over (`row-stream.schema.json`)."""
    if value is None:
        return None
    kind = field.type
    if kind in ("string", "decimal", "date", "datetime"):
        if not isinstance(value, str):
            raise CsvWriterError(f"Cell '{col_id[:64]}' must be a JSON string.")
        return value
    if kind == "int64":
        if isinstance(value, bool) or not isinstance(value, int):
            raise CsvWriterError(f"Cell '{col_id[:64]}' must be a whole JSON number.")
        return value
    if kind == "double":
        if isinstance(value, JsonFloat):
            return value.value
        if isinstance(value, bool) or not isinstance(value, int):
            raise CsvWriterError(f"Cell '{col_id[:64]}' must be a JSON number.")
        return -0.0 if isinstance(value, NegativeZero) else value
    if not isinstance(value, bool):
        raise CsvWriterError(f"Cell '{col_id[:64]}' must be a JSON boolean.")
    return value


#: A request with no `writerConfig` member, as opposed to one that carries null (which is refused).
ABSENT: Any = object()


def writer_bytes(schema_value: object, request_value: object, row_stream: object, writer_config: object = ABSENT) -> bytes:
    """A writer request (`conformance-runner.md` §2.2): the export columns from the schema and request, the rows decoded by type, the bytes written."""
    schema = parse_schema(schema_value)
    export = parse_request(request_value, schema).export
    if export is None:
        raise malformed("A writer request must carry an export request (exportFormat, EXP-1).")
    if not is_record(row_stream) or not isinstance(row_stream.get("rows"), list):
        raise malformed("A writer request must carry a rowStream with a 'rows' array.")
    config = {} if writer_config is ABSENT else writer_config
    if not is_record(config):
        raise malformed("'writerConfig' must be a JSON object.")
    if "hardenFormulaInjection" in config:
        raise malformed("'writerConfig' has no 'hardenFormulaInjection' member: hardening is the host's switch, never a request's (EXP-6).")
    options = resolve_options(export.format, config)
    columns: list[CsvColumn] = []
    for spec in export.column_specs:
        field = schema.fields.get(spec.col_id)
        if field is None:
            raise malformed(f"The export column '{spec.col_id[:64]}' is not declared.")
        columns.append(CsvColumn(col_id=spec.col_id, header=spec.header, type=field.type, format=spec.format))
    rows: list[Row] = []
    for raw in row_stream["rows"]:
        if not is_record(raw):
            raise malformed("Each row of the rowStream must be a JSON object.")
        row = raw
        rows.append({column.col_id: _decode(row.get(column.col_id), schema.fields[column.col_id], column.col_id) for column in columns})
    return write_csv_to_buffer(rows, columns, options)
