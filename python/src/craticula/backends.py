"""The backends this port compiles, in the order the driver declares them: the C# driver's order. Each turns a request into the artifact value to write."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .agrid.request import ParseOptions
from .compiler import compile_request
from .mongo.compile import compile_mongo
from .search.compile import compile_search
from .sql import DIALECTS

Backend = Callable[[object, object, ParseOptions | None, bool, int | None], Any]


def _sql(name: str) -> Backend:
    def compile_sql(schema_value: object, request_value: object, options: ParseOptions | None, count_mode: bool, max_query_time_ms: int | None) -> Any:
        return compile_request(schema_value, request_value, options, count_mode, DIALECTS[name]).to_json_value()  # type: ignore[index]

    return compile_sql


BACKENDS: dict[str, Backend] = {**{name: _sql(name) for name in DIALECTS}, "mongo": compile_mongo, "search": compile_search}
