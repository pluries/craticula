from __future__ import annotations

from ..errors import INVALID_REQUEST, INVALID_SCHEMA, CompileError
from .dialect import COMPARISON_SYMBOL, Anchor, CaseMode, Dialect, Param, ParamSink, ScalarOp
from .escape import escape_pattern

_PATTERN_ESCAPE = "\\"
_COLLATION = {"insensitive": " COLLATE BINARY_CI", "sensitive": " COLLATE BINARY"}


def _collation(mode: CaseMode) -> str:
    return _COLLATION.get(mode, "")


def _reject_empty(value: Param, construct: str) -> None:
    """SQL-7: Oracle stores a zero-length string as NULL, so binding one compiles to a comparison against NULL, which is UNKNOWN for every row.

    The statement would be valid and silently wrong, so this dialect refuses it; `blank` and `notBlank` ask the question properly.
    """
    if value == "":
        raise CompileError(
            INVALID_REQUEST,
            f"Oracle stores a zero-length string as NULL, so an empty value in {construct} would silently match the wrong rows. "
            "Use the 'blank' or 'notBlank' operator instead.",
        )


def _like_pattern(anchor: Anchor, placeholder: str) -> str:
    if anchor == "anywhere":
        return f"'%' || {placeholder} || '%'"
    return f"{placeholder} || '%'" if anchor == "start" else f"'%' || {placeholder}"


class OracleDialect(Dialect):
    """Oracle: quoted identifiers, `:pN`, COLLATE BINARY_CI on the column, `||`, OFFSET/FETCH, native null position."""

    name = "oracle"
    empty_string_is_null = True

    def quote_identifier(self, identifier: str) -> str:
        if "\u0000" in identifier:
            raise CompileError(INVALID_SCHEMA, "An identifier cannot contain a NUL character.")
        return '"' + identifier.replace('"', '""') + '"'

    def placeholder(self, ordinal: int) -> str:
        return f":p{ordinal + 1}"

    def scalar(self, column: str, op: ScalarOp, value: Param, field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        _reject_empty(value, "a scalar comparison")
        return f"{column}{_collation(mode)} {COMPARISON_SYMBOL[op]} {sink.bind(value)}"

    def substring(self, column: str, anchor: Anchor, negated: bool, value: str, mode: CaseMode, sink: ParamSink) -> str:
        _reject_empty(value, "a substring match")
        placeholder = sink.bind(escape_pattern(value, _PATTERN_ESCAPE))
        return f"{column}{_collation(mode)} {'NOT LIKE' if negated else 'LIKE'} {_like_pattern(anchor, placeholder)} ESCAPE '{_PATTERN_ESCAPE}'"

    def set_membership(self, column: str, negated: bool, values: list[Param], field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        """One empty member poisons a NOT IN list, so every member is checked before any is bound."""
        for member in values:
            _reject_empty(member, "a set membership list")
        placeholders = [sink.bind(value) for value in values]
        return f"{column}{_collation(mode)} {'NOT IN' if negated else 'IN'} ({', '.join(placeholders)})"

    def sort_key(self, column: str, direction: str, nulls: str, mode: CaseMode) -> str:
        return f"{column}{_collation(mode)} {'ASC' if direction == 'asc' else 'DESC'} NULLS {'FIRST' if nulls == 'first' else 'LAST'}"

    def paging(self, offset: int, limit: int, sink: ParamSink) -> str:
        """The offset is bound first: the row-limiting clause spells it before the row count."""
        offset_placeholder = sink.bind(offset)
        return f"OFFSET {offset_placeholder} ROWS FETCH NEXT {sink.bind(limit)} ROWS ONLY"

    def row_limit(self, limit: int, sink: ParamSink) -> str:
        return f"FETCH FIRST {sink.bind(limit)} ROWS ONLY"
