from __future__ import annotations

from .agrid.request import ParseOptions
from .errors import UNSUPPORTED, CompileError
from .sql import DIALECTS
from .sql.builder import Artifact, BuildRequest, SetValuesBuildRequest, build, build_count, build_set_values
from .sql.dialect import Dialect
from .stages import prepare_row, prepare_set_values

__all__ = ["Artifact", "compile_request"]


def compile_request(
    schema_value: object,
    request_value: object,
    options: ParseOptions | None = None,
    count_mode: bool = False,
    dialect: Dialect | None = None,
) -> Artifact:
    """Compiles an AG Grid request against a GridSchema to a query for the dialect (PostgreSQL by default) with bound parameters.

    The request goes through every stage first (parse, allowlist, limits, coercion), then the SQL builder. A request with a top-level
    `setValuesRequest` is the distinct-values query (BM-3); `count_mode` is the count entry point (CNT-8).
    """
    target = dialect if dialect is not None else DIALECTS["postgres"]
    prepared_set = prepare_set_values(schema_value, request_value, options)
    if prepared_set is not None:
        if count_mode:
            raise CompileError(UNSUPPORTED, "Count mode counts the rows of a row request; a set-values request has no count.")
        return build_set_values(SetValuesBuildRequest(prepared_set.schema, prepared_set.col_id, prepared_set.filter, prepared_set.row_limit), target)
    prepared = prepare_row(schema_value, request_value, options, count_mode)
    ir = prepared.ir
    request = BuildRequest(
        schema=prepared.schema,
        filter=ir.get("filter"),
        sort=ir.get("sort"),
        page=ir.get("page"),
        projection=None if prepared.export is None else prepared.export.columns,
        group=ir.get("group"),
        aggregations=ir.get("aggregations"),
    )
    return build_count(request, target) if count_mode else build(request, target)
