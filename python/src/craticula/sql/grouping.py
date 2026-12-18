from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import INVALID_REQUEST, CompileError
from ..ir import AggregationIr, FilterNodeIr, GroupSpecIr, drill_down_of


@dataclass(frozen=True)
class GroupingPlan:
    #: The group column of the level on show; None at the leaf, where every group column is consumed.
    group_column: str | None
    drill_down: FilterNodeIr | None
    aggregations: list[AggregationIr] = field(default_factory=list)


def output_name(aggregation: AggregationIr) -> str:
    """AGG-2: the name an aggregate is projected under."""
    return str(aggregation.get("alias") or f"{aggregation['field']}_{aggregation['func']}")


def column_id(aggregation: AggregationIr) -> str:
    """AGG-2's ColumnVO.id: what a sort key names when it means this aggregate."""
    return str(aggregation.get("alias") or aggregation["field"])


def resolve_grouping(group: GroupSpecIr | None, aggregations: list[AggregationIr] | None) -> GroupingPlan | None:
    """GRP-1 to GRP-3: the level on show, its drill-down and its aggregates. None when the request is not grouped."""
    if group is None:
        return None
    columns = group["groupCols"]
    group_column: str | None = columns[len(group["groupKeys"])] if len(group["groupKeys"]) < len(columns) else None
    resolved = aggregations or []
    if group_column is not None:
        colliding = [str(index) for index, aggregation in enumerate(resolved) if output_name(aggregation) == group_column]
        if colliding:
            raise CompileError(
                INVALID_REQUEST,
                f"aggregations[{', '.join(colliding)}] resolve to the output name '{group_column[:64]}', which collides with this grouped level's own "
                "group column (GRP-3 projects it under that name). Give the valueCol an id (alias) that differs from it.",
                "requestParsing",
                "duplicate-output-name",
            )
    return GroupingPlan(group_column=group_column, drill_down=drill_down_of(group), aggregations=resolved)
