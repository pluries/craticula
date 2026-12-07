"""The IR (`spec/ir.schema.json`): the vendor-neutral request every compiler reads, as JSON-shaped dictionaries.

A dictionary, not a class, because the IR is a wire shape: it is validated against the JSON Schema in the tests, compared with the
other implementations' output, and its member names are the schema's. Shapes:

- typed value: `{"type": "string"|"int64"|"decimal"|"double"|"boolean"|"date"|"datetime"|"null", "value": ..., "zone": ...}`
- filter node: `{"type": "and"|"or", "nodes": [...]}`, `{"type": "not", "node": ...}` or a comparison
  `{"type": "comparison", "field", "op", "value"|"values"|"from"+"to"+"fromInclusive"+"toInclusive"}`
- sort item: `{"field", "direction": "asc"|"desc", "nullsPosition": "first"|"last"}`
- page: `{"mode": "range", "startRow", "endRow"}` or `{"mode": "none"}`
- group: `{"groupCols": [field, ...], "groupKeys": [typed value, ...]}`; aggregation: `{"field", "func", "alias"?}`
- ir: `{"filter"?, "sort"?, "group"?, "aggregations"?, "page"}`
"""

from __future__ import annotations

from typing import Any

TypedValueIr = dict[str, Any]
ComparisonIr = dict[str, Any]
FilterNodeIr = dict[str, Any]
SortItemIr = dict[str, Any]
PageIr = dict[str, Any]
GroupSpecIr = dict[str, Any]
AggregationIr = dict[str, Any]
Ir = dict[str, Any]


def drill_down_of(group: GroupSpecIr | None) -> FilterNodeIr | None:
    """GRP-2: the consumed group keys as an equality predicate per group column, ANDed (None when no key is consumed)."""
    if group is None:
        return None
    predicates: list[FilterNodeIr] = [
        {"type": "comparison", "field": group["groupCols"][i], "op": "eq", "value": value} for i, value in enumerate(group["groupKeys"])
    ]
    if not predicates:
        return None
    return predicates[0] if len(predicates) == 1 else {"type": "and", "nodes": predicates}
