from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from .schema import GridSchema

Direction = Literal["asc", "desc"]
Nulls = Literal["first", "last"]


@dataclass(frozen=True)
class SortKey:
    field: str
    direction: Direction
    nulls: Nulls
    #: True for the implicit stable-key tiebreaker the compiler added (SEM-6).
    appended: bool = False


def default_nulls(direction: Direction) -> Nulls:
    """SEM-3: the adapter's default null position, last on ascending and first on descending."""
    return "last" if direction == "asc" else "first"


def effective_sort(items: list[SortKey], schema: GridSchema) -> list[SortKey]:
    """SEM-6: the effective sort.

    Every field is listed once (a later occurrence is dropped); when the stable key orders exactly (any non-text type, or text declared
    case-sensitive) everything after its first occurrence is dropped; when the sort does not reach the stable key the tiebreaker
    `{stableKey, asc, last}` is appended. A case-insensitive text stable key keeps the keys after it and is appended unless the sort
    already ends in it. All keys are known to the schema: the caller refused any other.
    """
    stable = schema.fields.get(schema.stable_key)
    stop_at_stable_key = stable is not None and (stable.type != "string" or stable.case_sensitive)

    seen: set[str] = set()
    kept: list[SortKey] = []
    reached_stable_key = False
    for item in items:
        if item.field in seen:
            continue
        seen.add(item.field)
        kept.append(replace(item, appended=False))
        if stop_at_stable_key and item.field == schema.stable_key:
            reached_stable_key = True
            break

    ends_in_stable_key = bool(kept) and kept[-1].field == schema.stable_key
    total = reached_stable_key if stop_at_stable_key else ends_in_stable_key
    if total:
        return kept
    return [*kept, SortKey(field=schema.stable_key, direction="asc", nulls="last", appended=True)]


def grouped_sort(items: list[SortKey], group_column: str, aggregate_column_ids: list[str]) -> list[SortKey]:
    """GRP-4: the effective sort of a grouped level.

    The keys can name only the group column or an aggregate, and the group column is the stable key: a sort that names only those
    stops at the group column and otherwise gets it appended as the tiebreaker.
    """
    stop = all(item.field == group_column or item.field in aggregate_column_ids for item in items)
    seen: set[str] = set()
    kept: list[SortKey] = []
    reached = False
    for item in items:
        if item.field in seen:
            continue
        seen.add(item.field)
        kept.append(replace(item, appended=False))
        if stop and item.field == group_column:
            reached = True
            break
    total = reached if stop else bool(kept) and kept[-1].field == group_column
    return kept if total else [*kept, SortKey(field=group_column, direction="asc", nulls="last", appended=True)]
