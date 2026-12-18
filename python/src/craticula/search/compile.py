from __future__ import annotations

from typing import Any

from ..agrid.request import ParseOptions
from ..errors import UNSUPPORTED, CompileError
from ..stages import prepare_row, prepare_set_values
from .builder import SearchRequest, SearchSetValuesRequest, build, build_count, build_set_values, to_artifact


def compile_search(schema_value: object, request_value: object, options: ParseOptions | None, count_mode: bool, max_query_time_ms: int | None) -> Any:
    """An AG Grid request against a GridSchema to an OpenSearch or Elasticsearch body (one shared DSL subset, OSE-14), as an ordered artifact."""
    prepared_set = prepare_set_values(schema_value, request_value, options)
    if prepared_set is not None:
        if count_mode:
            raise CompileError(UNSUPPORTED, "Count mode counts the rows of a row request; a set-values request has no count.")
        return to_artifact(
            build_set_values(
                SearchSetValuesRequest(prepared_set.schema, prepared_set.col_id, prepared_set.filter, prepared_set.search_prefix, prepared_set.row_limit, max_query_time_ms)
            )
        )
    prepared = prepare_row(schema_value, request_value, options, count_mode)
    ir = prepared.ir
    request = SearchRequest(
        schema=prepared.schema,
        filter=ir.get("filter"),
        sort=ir.get("sort"),
        page=ir.get("page"),
        group=ir.get("group"),
        aggregations=ir.get("aggregations"),
        max_query_time_ms=max_query_time_ms,
    )
    return to_artifact(build_count(request) if count_mode else build(request))
