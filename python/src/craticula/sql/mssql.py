from __future__ import annotations

from ..errors import INVALID_SCHEMA, CompileError
from .dialect import COMPARISON_SYMBOL, Anchor, CaseMode, Dialect, Param, ParamSink, ScalarOp
from .escape import escape_pattern_with_bracket

_PATTERN_ESCAPE = "\\"
_COLLATION = {"insensitive": " COLLATE Latin1_General_CI_AS", "sensitive": " COLLATE Latin1_General_CS_AS"}


def _collation(mode: CaseMode) -> str:
    return _COLLATION.get(mode, "")


def _like_pattern(anchor: Anchor, placeholder: str) -> str:
    if anchor == "anywhere":
        return f"'%' + {placeholder} + '%'"
    return f"{placeholder} + '%'" if anchor == "start" else f"'%' + {placeholder}"


class MssqlDialect(Dialect):
    """SQL Server (T-SQL): bracket quoting, `@pN`, a collation on the column both ways, `+` concatenation, OFFSET/FETCH, a bucket key for null position."""

    name = "mssql"
    distinct_values_use_group_by = True

    def quote_identifier(self, identifier: str) -> str:
        if "\u0000" in identifier:
            raise CompileError(INVALID_SCHEMA, "An identifier cannot contain a NUL character.")
        return "[" + identifier.replace("]", "]]") + "]"

    def placeholder(self, ordinal: int) -> str:
        return f"@p{ordinal + 1}"

    def scalar(self, column: str, op: ScalarOp, value: Param, field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        return f"{column}{_collation(mode)} {COMPARISON_SYMBOL[op]} {sink.bind(value)}"

    def substring(self, column: str, anchor: Anchor, negated: bool, value: str, mode: CaseMode, sink: ParamSink) -> str:
        placeholder = sink.bind(escape_pattern_with_bracket(value, _PATTERN_ESCAPE))
        return f"{column}{_collation(mode)} {'NOT LIKE' if negated else 'LIKE'} {_like_pattern(anchor, placeholder)} ESCAPE '{_PATTERN_ESCAPE}'"

    def set_membership(self, column: str, negated: bool, values: list[Param], field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        placeholders = [sink.bind(value) for value in values]
        return f"{column}{_collation(mode)} {'NOT IN' if negated else 'IN'} ({', '.join(placeholders)})"

    def sort_key(self, column: str, direction: str, nulls: str, mode: CaseMode) -> str:
        """SEM-3: T-SQL has no NULLS FIRST or LAST, so a leading key buckets the nulls. A case-sensitive key collates inside the bucket test too."""
        bucket = "DESC" if nulls == "first" else "ASC"
        tested = f"{column}{_collation(mode)}" if mode == "sensitive" else column
        return f"CASE WHEN {tested} IS NULL THEN 1 ELSE 0 END {bucket}, {column}{_collation(mode)} {'ASC' if direction == 'asc' else 'DESC'}"

    def paging(self, offset: int, limit: int, sink: ParamSink) -> str:
        """The offset is bound first: OFFSET/FETCH spells it before the row count."""
        offset_placeholder = sink.bind(offset)
        return f"OFFSET {offset_placeholder} ROWS FETCH NEXT {sink.bind(limit)} ROWS ONLY"

    def row_limit(self, limit: int, sink: ParamSink) -> str:
        """FETCH is illegal without an OFFSET on this engine, so the cap spells a literal zero."""
        return f"OFFSET 0 ROWS FETCH NEXT {sink.bind(limit)} ROWS ONLY"
