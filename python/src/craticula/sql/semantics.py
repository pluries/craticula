from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..schema import Field
from .dialect import CaseMode

CaseMechanism = Literal["none", "collation", "patternMatch"]


@dataclass(frozen=True)
class CaseDecision:
    mode: CaseMode
    mechanism: CaseMechanism


_COLLATION_OPS = frozenset({"eq", "neq", "gt", "gte", "lt", "lte", "in", "notIn"})
_PATTERN_OPS = frozenset({"contains", "notContains", "startsWith", "endsWith"})


def _mode_of(field: Field) -> CaseMode:
    if field.type != "string":
        return "notApplicable"
    return "sensitive" if field.case_sensitive else "insensitive"


def case_sensitivity(field: Field, op: str) -> CaseDecision:
    """SEM-1: how a filter operator compares the field's text. One mechanism per operator family, collation or pattern match."""
    mode = _mode_of(field)
    if mode != "insensitive":
        return CaseDecision(mode, "none")
    if op in _COLLATION_OPS:
        return CaseDecision(mode, "collation")
    return CaseDecision(mode, "patternMatch" if op in _PATTERN_OPS else "none")


def ordering_case_sensitivity(field: Field, grouped: bool, appended_tiebreaker: bool = False) -> CaseMode:
    """SEM-1: the mode for an ORDER BY key and a group key. A grouped level and an appended tiebreaker are never folded."""
    if grouped or appended_tiebreaker:
        return "notApplicable"
    return _mode_of(field)


def is_null_inclusive(op: str) -> bool:
    """SEM-2: a negative operator keeps the rows where the column is NULL."""
    return op in ("neq", "notContains", "notIn")


def blank_is_null_or_empty(field_type: str) -> bool:
    """SEM-2: `blank` on text means NULL or the empty string, on any other type NULL only."""
    return field_type == "string"
