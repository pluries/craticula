from __future__ import annotations

from ..errors import INVALID_SCHEMA, CompileError
from .dialect import COMPARISON_SYMBOL, Anchor, CaseMode, Dialect, Param, ParamSink, ScalarOp
from .escape import escape_pattern

#: SEM-1: the case-insensitive collation of the PostgreSQL dialect, the name the fixtures pin.
CASE_INSENSITIVE_COLLATION = "craticula_ci"
_PATTERN_ESCAPE = "\\"
#: SQL-8: decimal, date and datetime values travel as text, and PostgreSQL has no `numeric = text`, so the placeholder is cast.
_CAST = {"decimal": "numeric", "date": "date", "datetime": "timestamptz"}


def _collated(column: str, mode: CaseMode) -> str:
    return f"{column} COLLATE {CASE_INSENSITIVE_COLLATION}" if mode == "insensitive" else column


def _cast_suffix(field_type: str, array: bool) -> str:
    cast = _CAST.get(field_type)
    if cast is None:
        return ""
    return f"::{cast}[]" if array else f"::{cast}"


def _like_pattern(anchor: Anchor, placeholder: str) -> str:
    if anchor == "anywhere":
        return f"'%' || {placeholder} || '%'"
    return f"{placeholder} || '%'" if anchor == "start" else f"'%' || {placeholder}"


class PostgresDialect(Dialect):
    name = "postgres"

    def quote_identifier(self, identifier: str) -> str:
        if "\u0000" in identifier:
            raise CompileError(INVALID_SCHEMA, "An identifier cannot contain a NUL character.")
        return '"' + identifier.replace('"', '""') + '"'

    def placeholder(self, ordinal: int) -> str:
        return f"${ordinal + 1}"

    def scalar(self, column: str, op: ScalarOp, value: Param, field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        return f"{_collated(column, mode)} {COMPARISON_SYMBOL[op]} {sink.bind(value)}{_cast_suffix(field_type, False)}"

    def substring(self, column: str, anchor: Anchor, negated: bool, value: str, mode: CaseMode, sink: ParamSink) -> str:
        operator = ("NOT " if negated else "") + ("ILIKE" if mode == "insensitive" else "LIKE")
        placeholder = sink.bind(escape_pattern(value, _PATTERN_ESCAPE))
        return f"{column} {operator} {_like_pattern(anchor, placeholder)} ESCAPE '{_PATTERN_ESCAPE}'"

    def set_membership(self, column: str, negated: bool, values: list[Param], field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        """SQL-4: one array parameter, so the number of placeholders never depends on the number of values."""
        placeholder = f"{sink.bind(values)}{_cast_suffix(field_type, True)}"
        collated = _collated(column, mode)
        return f"{collated} <> ALL({placeholder})" if negated else f"{collated} = ANY({placeholder})"

    def sort_key(self, column: str, direction: str, nulls: str, mode: CaseMode) -> str:
        return f"{_collated(column, mode)} {'ASC' if direction == 'asc' else 'DESC'} NULLS {'FIRST' if nulls == 'first' else 'LAST'}"

    def paging(self, offset: int, limit: int, sink: ParamSink) -> str:
        """The limit is bound first, as the fixtures pin."""
        limit_placeholder = sink.bind(limit)
        return f"LIMIT {limit_placeholder} OFFSET {sink.bind(offset)}"

    def row_limit(self, limit: int, sink: ParamSink) -> str:
        return f"LIMIT {sink.bind(limit)}"
