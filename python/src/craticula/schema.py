from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .agrid.filter_node import read_filter_node
from .agrid.values import Obj, is_record
from .errors import ALLOWLIST, INVALID_SCHEMA, UNKNOWN_FIELD, UNSUPPORTED, CompileError, RejectionReason

FIELD_TYPES = ("string", "int64", "decimal", "double", "boolean", "date", "datetime")
AGGREGATIONS = ("sum", "min", "max", "avg", "count")
SEARCH_MODES = ("substring", "analyzed")


@dataclass(frozen=True)
class SqlMapping:
    kind: str
    text: str


@dataclass(frozen=True)
class SearchMapping:
    field: str
    keyword_sub_field: str | None = None
    normalized_sub_field: str | None = None


@dataclass(frozen=True)
class FieldFormat:
    date_pattern: str | None = None
    decimal_separator: str | None = None


@dataclass(frozen=True)
class Field:
    type: str
    filterable: bool
    sortable: bool
    groupable: bool
    aggregatable: tuple[str, ...]
    exportable: bool
    #: SC-3: a text field declared case-sensitive. Anything else that is text folds case (SEM-1).
    case_sensitive: bool
    search_mode: str = "substring"
    label: str | None = None
    format: FieldFormat | None = None
    #: The SQL mapping, the only text of a schema that reaches SQL. None when the field has no SQL mapping.
    sql: SqlMapping | None = None
    mongo_path: str | None = None
    search: SearchMapping | None = None

    @property
    def column(self) -> str:
        """The plain physical column (`physical.sql.column`). A field mapped any other way, or not at all, cannot be read as one."""
        if self.sql is None:
            raise CompileError(INVALID_SCHEMA, "A field has no physical.sql mapping.")
        if self.sql.kind != "column":
            raise CompileError(UNSUPPORTED, "A field maps to a qualified column or an expression; this compiler reads plain columns only.")
        return self.sql.text


@dataclass(frozen=True)
class GridSchema:
    mode: Literal["strict", "lenient"]
    source: str
    stable_key: str
    #: Declared fields in schema order, keyed by colId. A dictionary, so a colId such as `__class__` is just a name.
    fields: dict[str, Field]
    #: SC-5: the host's static filter, an IR filter node, validated when the schema is read.
    static_filter: Any = None


def _invalid(message: str) -> CompileError:
    return CompileError(INVALID_SCHEMA, message)


def _only(value: Obj, allowed: tuple[str, ...], where: str) -> None:
    for key in value:
        if key not in allowed:
            raise _invalid(f"{where} has an unknown member '{key}'.")


def _text(value: object, where: str, max_length: int | None = None) -> str:
    if not isinstance(value, str) or value == "" or (max_length is not None and len(value) > max_length):
        suffix = "" if max_length is None else f" of at most {max_length} characters"
        raise _invalid(f"{where} must be a non-empty string{suffix}.")
    return value


def _flag(value: object, fallback: bool, where: str) -> bool:
    if value is None:
        return fallback
    if not isinstance(value, bool):
        raise _invalid(f"{where} must be true or false.")
    return value


def _parse_sql(value: object, col_id: str) -> SqlMapping:
    where = f"Field '{col_id}' physical.sql"
    if not isinstance(value, dict):
        raise _invalid(f"{where} must be an object.")
    keys = list(value)
    kind = keys[0] if len(keys) == 1 else None
    if kind not in ("column", "qualifiedColumn", "expression"):
        raise _invalid(f"{where} must hold exactly one of column, qualifiedColumn or expression.")
    return SqlMapping(kind=kind, text=_text(value[kind], f"{where}.{kind}"))


def _parse_search(value: object, where: str) -> SearchMapping:
    if not isinstance(value, dict):
        raise _invalid(f"{where}.search must be an object.")
    _only(value, ("field", "keywordSubField", "normalizedSubField"), f"{where}.search")
    keyword = value.get("keywordSubField")
    normalized = value.get("normalizedSubField")
    return SearchMapping(
        field=_text(value.get("field"), f"{where}.search.field"),
        keyword_sub_field=None if keyword is None else _text(keyword, f"{where}.search.keywordSubField"),
        normalized_sub_field=None if normalized is None else _text(normalized, f"{where}.search.normalizedSubField"),
    )


def _parse_physical(value: object, col_id: str) -> tuple[SqlMapping | None, str | None, SearchMapping | None]:
    if value is None:
        return None, None, None
    where = f"Field '{col_id}' physical"
    if not isinstance(value, dict):
        raise _invalid(f"{where} must be an object.")
    _only(value, ("sql", "mongo", "search"), where)
    sql = None if value.get("sql") is None else _parse_sql(value["sql"], col_id)
    mongo_path = None
    mongo = value.get("mongo")
    if mongo is not None:
        if not isinstance(mongo, dict):
            raise _invalid(f"{where}.mongo must be an object.")
        _only(mongo, ("path",), f"{where}.mongo")
        mongo_path = _text(mongo.get("path"), f"{where}.mongo.path")
    search = None if value.get("search") is None else _parse_search(value["search"], where)
    return sql, mongo_path, search


def _parse_text_options(options: object, where: str) -> tuple[bool, str]:
    if options is None:
        return False, "substring"
    if not isinstance(options, dict):
        raise _invalid(f"{where} text must be an object.")
    _only(options, ("caseSensitivity", "searchMode"), f"{where} text")
    sensitivity = options.get("caseSensitivity")
    if sensitivity is not None and sensitivity not in ("insensitive", "sensitive"):
        raise _invalid(f"{where} text.caseSensitivity must be 'insensitive' or 'sensitive'.")
    mode = options.get("searchMode")
    if mode is not None and mode not in SEARCH_MODES:
        raise _invalid(f"{where} text.searchMode must be 'substring' or 'analyzed'.")
    return sensitivity == "sensitive", mode or "substring"


def _parse_format(options: object, where: str) -> FieldFormat | None:
    if options is None:
        return None
    if not isinstance(options, dict):
        raise _invalid(f"{where} format must be an object.")
    _only(options, ("datePattern", "decimalSeparator"), f"{where} format")
    pattern = options.get("datePattern")
    separator = options.get("decimalSeparator")
    return FieldFormat(
        date_pattern=None if pattern is None else _text(pattern, f"{where} format.datePattern"),
        decimal_separator=None if separator is None else _text(separator, f"{where} format.decimalSeparator", 1),
    )


def _parse_aggregatable(value: object, where: str) -> tuple[str, ...]:
    raw = [] if value is None else value
    if not isinstance(raw, list) or not all(isinstance(a, str) and a in AGGREGATIONS for a in raw) or len(set(raw)) != len(raw):
        raise _invalid(f"{where} aggregatable must be a list of distinct functions from {', '.join(AGGREGATIONS)}.")
    return tuple(raw)


def _parse_field(col_id: str, value: object) -> Field:
    where = f"Field '{col_id}'"
    if not isinstance(value, dict):
        raise _invalid(f"{where} must be an object.")
    _only(value, ("type", "filterable", "sortable", "groupable", "aggregatable", "physical", "text", "exportable", "label", "format"), where)
    field_type = value.get("type")
    if not isinstance(field_type, str) or field_type not in FIELD_TYPES:
        raise _invalid(f"{where} has no declared type from {', '.join(FIELD_TYPES)}.")
    case_sensitive, search_mode = _parse_text_options(value.get("text"), where)
    sql, mongo_path, search = _parse_physical(value.get("physical"), col_id)
    label = value.get("label")
    return Field(
        type=field_type,
        filterable=_flag(value.get("filterable"), True, f"{where} filterable"),
        sortable=_flag(value.get("sortable"), True, f"{where} sortable"),
        groupable=_flag(value.get("groupable"), False, f"{where} groupable"),
        aggregatable=_parse_aggregatable(value.get("aggregatable"), where),
        exportable=_flag(value.get("exportable"), True, f"{where} exportable"),
        case_sensitive=case_sensitive,
        search_mode=search_mode,
        label=None if label is None else _text(label, f"{where} label"),
        format=_parse_format(value.get("format"), where),
        sql=sql,
        mongo_path=mongo_path,
        search=search,
    )


def _check_static_filter(static_filter: object) -> None:
    """SC-5: a malformed static filter is a mistake of the host's schema, found when the schema is read, before any request is looked at."""
    try:
        read_filter_node(static_filter)
    except CompileError as error:
        raise _invalid(f"The schema's staticFilter is not a valid filter node: {error.message}") from error


def parse_schema(value: object) -> GridSchema:
    """Reads and validates a GridSchema (`spec/grid-schema.schema.json`, SC-1 to SC-5). Raises a CompileError naming the problem."""
    if not is_record(value):
        raise _invalid("The schema must be a JSON object.")
    _only(value, ("mode", "source", "stableKey", "fields", "staticFilter"), "The schema")
    mode = value.get("mode", "strict")
    if mode != "strict" and mode != "lenient":
        raise _invalid("The schema's mode must be 'strict' or 'lenient'.")
    source = _text(value.get("source"), "The schema's source")
    stable_key = _text(value.get("stableKey"), "The schema's stableKey")
    raw_fields = value.get("fields")
    if not is_record(raw_fields) or len(raw_fields) == 0:
        raise _invalid("The schema's fields must be an object with at least one field.")
    fields = {col_id: _parse_field(col_id, raw) for col_id, raw in raw_fields.items()}
    if stable_key not in fields:
        raise _invalid(f"The stableKey '{stable_key}' is not a declared field.")
    static_filter = value.get("staticFilter")
    if "staticFilter" in value:
        _check_static_filter(static_filter)
    return GridSchema(mode=mode, source=source, stable_key=stable_key, fields=fields, static_filter=static_filter)


def check_columns(schema: GridSchema, columns: list[str], use: str) -> list[str]:
    """SC-1 and SC-2, the allowlist. Every column a request names is checked against the schema.

    An undeclared column, and a field declared `filterable: false` when it is used to filter, as a set-values target or as a drill-down
    key, is refused in `strict` mode as `allowlist` and stripped from the list in `lenient` mode. A sort column that is undeclared or
    not sortable is refused as unknown. A grouped level (`sortLevel`) resolves its own sort keys (the group column, an aggregate's id, GRP-4),
    so only the `sortable` flag is checked there, on the names the schema declares. Returns the columns that remain.
    """
    kept: list[str] = []
    needs_filterable = use in ("filter", "setValues", "groupKey")
    for column in columns:
        field = schema.fields.get(column)
        refusal: tuple[RejectionReason, str] | None = None
        if field is None:
            if use == "sortLevel":
                kept.append(column)
                continue
            refusal = ("unknown-field", f"The column '{column}' is not a declared field of the schema.")
        elif needs_filterable and not field.filterable:
            refusal = ("field-not-filterable", f"The column '{column}' is declared filterable: false and cannot be used here.")
        elif use in ("sort", "sortLevel") and not field.sortable:
            refusal = ("unknown-field", f"The sort column '{column}' is declared sortable: false.")
        if refusal is None:
            kept.append(column)
        elif schema.mode == "strict":
            raise CompileError(UNKNOWN_FIELD, refusal[1], ALLOWLIST, refusal[0])
    return kept
