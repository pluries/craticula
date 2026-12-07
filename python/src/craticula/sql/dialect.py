"""What differs between engines (SQL-1 to SQL-8). The builder holds everything else."""

from __future__ import annotations

from typing import Any, Literal, Protocol

DialectName = Literal["postgres", "mssql", "mysql", "oracle", "sqlite"]
#: A bound value. A list is one array parameter (PostgreSQL set membership).
Param = Any
ScalarOp = Literal["eq", "neq", "gt", "gte", "lt", "lte"]
Anchor = Literal["anywhere", "start", "end"]
#: SEM-1: whether a text comparison folds case, is exact, or does not apply (not text).
CaseMode = Literal["notApplicable", "insensitive", "sensitive"]

COMPARISON_SYMBOL: dict[str, str] = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


class ParamSink(Protocol):
    """The only way a value reaches a query: the sink hands back the placeholder to write into the text."""

    def bind(self, value: Param) -> str: ...


class Dialect:
    name: DialectName
    #: SQL-7: the engine treats the empty string as NULL.
    empty_string_is_null: bool = False
    #: GRP-6(f): the distinct-values query groups instead of using DISTINCT.
    distinct_values_use_group_by: bool = False
    #: Instants are bound with exactly three fractional digits.
    datetime_bounds_are_fixed_width: bool = False

    def quote_identifier(self, identifier: str) -> str:
        raise NotImplementedError

    def placeholder(self, ordinal: int) -> str:
        """The placeholder of the parameter at a zero-based position."""
        raise NotImplementedError

    def scalar(self, column: str, op: ScalarOp, value: Param, field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        raise NotImplementedError

    def substring(self, column: str, anchor: Anchor, negated: bool, value: str, mode: CaseMode, sink: ParamSink) -> str:
        raise NotImplementedError

    def set_membership(self, column: str, negated: bool, values: list[Param], field_type: str, mode: CaseMode, sink: ParamSink) -> str:
        raise NotImplementedError

    def sort_key(self, column: str, direction: str, nulls: str, mode: CaseMode) -> str:
        raise NotImplementedError

    def paging(self, offset: int, limit: int, sink: ParamSink) -> str:
        raise NotImplementedError

    def row_limit(self, limit: int, sink: ParamSink) -> str:
        raise NotImplementedError
