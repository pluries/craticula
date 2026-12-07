from __future__ import annotations

from ..errors import INVALID_SCHEMA, CompileError
from .dialect import COMPARISON_SYMBOL, Anchor, CaseMode, Dialect, Param, ParamSink, ScalarOp
from .escape import escape_pattern

_PATTERN_ESCAPE = "\\"
#: The escape clause as MySQL reads its string literal: two backslashes spell one.
_PATTERN_ESCAPE_LITERAL = "\\\\"


def _like_pattern(anchor: Anchor, placeholder: str) -> str:
    if anchor == "anywhere":
        return f"CONCAT('%', {placeholder}, '%')"
    return f"CONCAT({placeholder}, '%')" if anchor == "start" else f"CONCAT('%', {placeholder})"


class MysqlDialect(Dialect):
    """MySQL: backtick quoting, positional `?`, the column's own (case-insensitive) collation, CONCAT, LIMIT/OFFSET, ISNULL for null position."""

    name = "mysql"

    def quote_identifier(self, identifier: str) -> str:
        if "\u0000" in identifier:
            raise CompileError(INVALID_SCHEMA, "An identifier cannot contain a NUL character.")
        return "`" + identifier.replace("`", "``") + "`"

    def placeholder(self, ordinal: int) -> str:
        return "?"

    def scalar(self, column: str, op: ScalarOp, value: Param, field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        return f"{column} {COMPARISON_SYMBOL[op]} {sink.bind(value)}"

    def substring(self, column: str, anchor: Anchor, negated: bool, value: str, mode: CaseMode, sink: ParamSink) -> str:
        placeholder = sink.bind(escape_pattern(value, _PATTERN_ESCAPE))
        return f"{column} {'NOT LIKE' if negated else 'LIKE'} {_like_pattern(anchor, placeholder)} ESCAPE '{_PATTERN_ESCAPE_LITERAL}'"

    def set_membership(self, column: str, negated: bool, values: list[Param], field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        placeholders = [sink.bind(value) for value in values]
        return f"{column} {'NOT IN' if negated else 'IN'} ({', '.join(placeholders)})"

    def sort_key(self, column: str, direction: str, nulls: str, mode: CaseMode) -> str:
        """SEM-3: no NULLS FIRST or LAST, so ISNULL buckets the nulls ahead of the key."""
        return f"ISNULL({column}) {'DESC' if nulls == 'first' else 'ASC'}, {column} {'ASC' if direction == 'asc' else 'DESC'}"

    def paging(self, offset: int, limit: int, sink: ParamSink) -> str:
        limit_placeholder = sink.bind(limit)
        return f"LIMIT {limit_placeholder} OFFSET {sink.bind(offset)}"

    def row_limit(self, limit: int, sink: ParamSink) -> str:
        return f"LIMIT {sink.bind(limit)}"
