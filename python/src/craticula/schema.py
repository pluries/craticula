from __future__ import annotations

from dataclasses import dataclass

from .errors import INVALID_SCHEMA, UNSUPPORTED, CompileError

FIELD_TYPES = ("string", "int64", "decimal", "double", "boolean", "date", "datetime")


@dataclass(frozen=True)
class Field:
    type: str
    sortable: bool
    exportable: bool
    #: The physical column (`physical.sql.column`), the only text of a schema that reaches the SQL.
    column: str
    #: SC-3: a text field declared case-sensitive. Anything else that is text folds case (SEM-1).
    case_sensitive: bool


@dataclass(frozen=True)
class GridSchema:
    source: str
    stable_key: str
    #: Declared fields in schema order, keyed by colId.
    fields: dict[str, Field]


def _require_text(value: object, what: str) -> str:
    if not isinstance(value, str) or value == "":
        raise CompileError(INVALID_SCHEMA, f"{what} must be a non-empty string.")
    return value


def _parse_field(col_id: str, value: object) -> Field:
    if not isinstance(value, dict):
        raise CompileError(INVALID_SCHEMA, f"Field '{col_id}' must be an object.")
    field_type = value.get("type")
    if not isinstance(field_type, str) or field_type not in FIELD_TYPES:
        raise CompileError(INVALID_SCHEMA, f"Field '{col_id}' has no declared type from {', '.join(FIELD_TYPES)}.")
    physical = value.get("physical")
    sql = physical.get("sql") if isinstance(physical, dict) else None
    if not isinstance(sql, dict):
        raise CompileError(INVALID_SCHEMA, f"Field '{col_id}' has no physical.sql mapping.")
    if "qualifiedColumn" in sql or "expression" in sql:
        raise CompileError(UNSUPPORTED, f"Field '{col_id}' maps to a qualified column or an expression; this driver reads plain columns only.")
    text = value.get("text")
    return Field(
        type=field_type,
        sortable=value.get("sortable") is not False,
        exportable=value.get("exportable") is not False,
        column=_require_text(sql.get("column"), f"Field '{col_id}' physical.sql.column"),
        case_sensitive=isinstance(text, dict) and text.get("caseSensitivity") == "sensitive",
    )


def parse_schema(value: object) -> GridSchema:
    """Reads the parts of a GridSchema (`spec/grid-schema.schema.json`) this skeleton compiles with."""
    if not isinstance(value, dict):
        raise CompileError(INVALID_SCHEMA, "The schema must be a JSON object.")
    source = _require_text(value.get("source"), "The schema's source")
    stable_key = _require_text(value.get("stableKey"), "The schema's stableKey")
    if value.get("staticFilter") is not None:
        raise CompileError(UNSUPPORTED, "The schema declares a staticFilter (SC-5); this driver does not apply one, so it refuses rather than drop the host's condition.")
    raw_fields = value.get("fields")
    if not isinstance(raw_fields, dict):
        raise CompileError(INVALID_SCHEMA, "The schema's fields must be an object.")
    fields = {col_id: _parse_field(col_id, raw) for col_id, raw in raw_fields.items()}
    if stable_key not in fields:
        raise CompileError(INVALID_SCHEMA, f"The stableKey '{stable_key}' is not a declared field.")
    return GridSchema(source=source, stable_key=stable_key, fields=fields)
