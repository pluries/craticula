from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..errors import INVALID_REQUEST, REQUEST_PARSING, CompileError
from ..ir import AggregationIr, GroupSpecIr, TypedValueIr
from .filter_node import read_typed_value
from .values import MAX_SAFE_INTEGER, Obj, is_record, malformed, required_string, unknown_operator

_MAX_GROUP_COLS = 64
_MAX_GROUP_KEYS = 64
_MAX_FIELD = 256
_MAX_ALIAS = 64
_ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*", re.ASCII)
_FUNCS = frozenset({"sum", "min", "max", "avg", "count"})

AUTO_GROUP_COLUMN = "ag-Grid-AutoColumn"


@dataclass(frozen=True)
class ColumnVo:
    id: str
    field: str
    agg_func: Any


def _read_columns(root: Obj, name: str, maximum: int) -> list[ColumnVo]:
    raw = root.get(name)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise malformed(f"'{name}' must be an array.")
    if len(raw) > maximum:
        raise malformed(f"'{name}' has more than {maximum} entries.")
    columns: list[ColumnVo] = []
    for i, entry in enumerate(raw):
        if not is_record(entry):
            raise malformed(f"'{name}[{i}]' must be an object.")
        column_id = required_string(entry, "id", f"{name}[{i}]")
        field = entry["field"] if isinstance(entry.get("field"), str) else column_id
        if column_id == "" or field == "" or len(field) > _MAX_FIELD:
            raise malformed(f"'{name}[{i}]' needs a non-empty id and a field of at most {_MAX_FIELD} characters.")
        columns.append(ColumnVo(id=column_id, field=field, agg_func=entry.get("aggFunc")))
    return columns


def _read_group_keys(root: Obj) -> list[TypedValueIr]:
    raw = root.get("groupKeys")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise malformed("'groupKeys' must be an array.")
    if len(raw) > _MAX_GROUP_KEYS:
        raise malformed(f"'groupKeys' has more than {_MAX_GROUP_KEYS} entries.")
    return [read_typed_value(key, f"groupKeys[{i}]") for i, key in enumerate(raw)]


def _read_aggregations(root: Obj, exporting: bool) -> list[AggregationIr]:
    seen: set[str] = set()
    aggregations: list[AggregationIr] = []
    for column in _read_columns(root, "valueCols", MAX_SAFE_INTEGER):
        func = column.agg_func
        if not isinstance(func, str):
            raise malformed(f"The value column '{column.id[:64]}' needs an 'aggFunc'.")
        if func not in _FUNCS:
            raise unknown_operator(f"The aggregation function '{func[:64]}' is not one of sum, min, max, avg, count.")
        alias = None if column.id == column.field else column.id
        if exporting:
            aggregations.append({"field": column.field, "func": func})
            continue
        if alias is not None and (len(alias) > _MAX_ALIAS or _ALIAS.fullmatch(alias) is None):
            raise malformed(f"The alias '{alias[:64]}' is not an identifier of at most {_MAX_ALIAS} characters.")
        output = alias if alias is not None else f"{column.field}_{func}"
        if output in seen:
            raise CompileError(INVALID_REQUEST, f"Two aggregations resolve to the output name '{output[:64]}'.", REQUEST_PARSING, "duplicate-output-name")
        seen.add(output)
        aggregations.append({"field": column.field, "func": func} if alias is None else {"field": column.field, "func": func, "alias": alias})
    return aggregations


@dataclass(frozen=True)
class ParsedGroups:
    row_group_cols: list[ColumnVo]
    group: GroupSpecIr | None
    aggregations: list[AggregationIr] | None


def parse_groups(root: Obj, exporting: bool = False) -> ParsedGroups:
    """The row-group state and the aggregations of a request.

    An export discards both (EXP-1(a)), so it skips the checks that only concern a grouped query: duplicate names, aliases and a
    drill-down path longer than the group columns.
    """
    row_group_cols = _read_columns(root, "rowGroupCols", _MAX_GROUP_COLS)
    group_cols = [column.field for column in row_group_cols]
    group_keys = _read_group_keys(root)
    if not group_cols and group_keys:
        raise malformed("'groupKeys' needs 'rowGroupCols'.")
    if not exporting and len(group_keys) > len(group_cols):
        raise malformed("'groupKeys' has more entries than 'rowGroupCols'.")
    aggregations = _read_aggregations(root, exporting)
    return ParsedGroups(
        row_group_cols=row_group_cols,
        group={"groupCols": group_cols, "groupKeys": group_keys} if group_cols else None,
        aggregations=aggregations or None,
    )


def resolve_auto_column(col_id: str, group: GroupSpecIr | None, row_group_cols: list[ColumnVo]) -> tuple[str, list[str]] | None:
    """Resolves a sort on an auto group column (`ag-Grid-AutoColumn`, `ag-Grid-AutoColumn-<ColumnVO.id>`).

    Returns None for a column the request cannot resolve to anything to order by (the drill-down leaf, where every group column is
    consumed), and otherwise the field to sort by plus the group fields AG Grid's sort coupling sends beside it. An auto column that
    names no group column stays as written, to fail as the unknown column it is.
    """
    if len(col_id) > len(AUTO_GROUP_COLUMN):
        source_id = col_id[len(AUTO_GROUP_COLUMN) + 1 :]
        match = next((column for column in row_group_cols if column.id == source_id), None)
        return (col_id, []) if match is None else (match.field, [match.field])
    if group is None:
        return col_id, []
    level = len(group["groupKeys"])
    if level >= len(group["groupCols"]):
        return None
    return group["groupCols"][level], [column.field for column in row_group_cols]
