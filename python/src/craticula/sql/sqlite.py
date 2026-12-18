from __future__ import annotations

from ..errors import INVALID_SCHEMA, CompileError
from .dialect import COMPARISON_SYMBOL, Anchor, CaseMode, Dialect, Param, ParamSink, ScalarOp
from .escape import escape_pattern

_PATTERN_ESCAPE = "\\"


def _escape_glob(value: str) -> str:
    """SQLite's GLOB has no escape clause: a wildcard is matched literally inside brackets."""
    return "".join(f"[{character}]" if character in ("*", "?", "[") else character for character in value)


def _like_pattern(anchor: Anchor, placeholder: str) -> str:
    if anchor == "anywhere":
        return f"'%' || {placeholder} || '%'"
    return f"{placeholder} || '%'" if anchor == "start" else f"'%' || {placeholder}"


def _glob_pattern(anchor: Anchor, placeholder: str) -> str:
    if anchor == "anywhere":
        return f"'*' || {placeholder} || '*'"
    return f"{placeholder} || '*'" if anchor == "start" else f"'*' || {placeholder}"


def _collated_column(column: str, mode: CaseMode) -> str:
    return f"{column} COLLATE NOCASE" if mode == "insensitive" else column


def _collated_value(placeholder: str, mode: CaseMode) -> str:
    return f"{placeholder} COLLATE NOCASE" if mode == "insensitive" else placeholder


class SqliteDialect(Dialect):
    """SQLite: quoted identifiers, positional `?`, NOCASE on the value for a comparison and on the column elsewhere, GLOB for a case-sensitive match."""

    name = "sqlite"
    #: A datetime is TEXT here, compared character by character, so a bound carries the same three-digit fraction the host stores.
    datetime_bounds_are_fixed_width = True

    def quote_identifier(self, identifier: str) -> str:
        if "\u0000" in identifier:
            raise CompileError(INVALID_SCHEMA, "An identifier cannot contain a NUL character.")
        return '"' + identifier.replace('"', '""') + '"'

    def placeholder(self, ordinal: int) -> str:
        return "?"

    def scalar(self, column: str, op: ScalarOp, value: Param, field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        """SEM-1: SQLite takes the left operand's collation if it has one, else the right's, so the value is collated and the column stays bare."""
        return f"{column} {COMPARISON_SYMBOL[op]} {_collated_value(sink.bind(value), mode)}"

    def substring(self, column: str, anchor: Anchor, negated: bool, value: str, mode: CaseMode, sink: ParamSink) -> str:
        if mode != "insensitive":
            glob_placeholder = sink.bind(_escape_glob(value))
            return f"{column} {'NOT GLOB' if negated else 'GLOB'} {_glob_pattern(anchor, glob_placeholder)}"
        placeholder = sink.bind(escape_pattern(value, _PATTERN_ESCAPE))
        return f"{column} {'NOT LIKE' if negated else 'LIKE'} {_like_pattern(anchor, placeholder)} ESCAPE '{_PATTERN_ESCAPE}'"

    def set_membership(self, column: str, negated: bool, values: list[Param], field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        """`x IN (...)` takes x's own collation, so it goes on the column here."""
        placeholders = [sink.bind(value) for value in values]
        return f"{_collated_column(column, mode)} {'NOT IN' if negated else 'IN'} ({', '.join(placeholders)})"

    def sort_key(self, column: str, direction: str, nulls: str, mode: CaseMode) -> str:
        return f"{_collated_column(column, mode)} {'ASC' if direction == 'asc' else 'DESC'} NULLS {'FIRST' if nulls == 'first' else 'LAST'}"

    def paging(self, offset: int, limit: int, sink: ParamSink) -> str:
        limit_placeholder = sink.bind(limit)
        return f"LIMIT {limit_placeholder} OFFSET {sink.bind(offset)}"

    def row_limit(self, limit: int, sink: ParamSink) -> str:
        return f"LIMIT {sink.bind(limit)}"
