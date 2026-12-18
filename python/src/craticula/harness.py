from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .agrid.dates import parse_iso_instant
from .agrid.request import ParseOptions
from .agrid.values import Obj, is_record, malformed, whole_number

_MAX_SAFE_INTEGER = 9_007_199_254_740_991
_INT32_MAX = 2_147_483_647


@dataclass(frozen=True)
class Harness:
    options: ParseOptions
    count_mode: bool
    #: TL-1 to TL-4: the host's maximum query time in milliseconds, carried by the document compilers. Never read from a wire request's own members.
    max_query_time_ms: int | None = None


def _now(value: object) -> datetime | None:
    if value is None:
        return None
    instant = parse_iso_instant(value) if isinstance(value, str) else None
    if instant is None:
        raise malformed("'requestContext.now' must be an ISO-8601 instant.")
    microseconds = int(instant.fraction[:6].ljust(6, "0")) if instant.fraction else 0
    local = datetime(instant.year, instant.month, instant.day, instant.hour, instant.minute, instant.second, microseconds, tzinfo=timezone.utc)
    return local - timedelta(minutes=instant.offset_minutes)


def _whole(value: object, name: str, lowest: int, highest: int) -> int | None:
    if value is None:
        return None
    whole = whole_number(value)
    if whole is None or whole < lowest or whole > highest:
        raise malformed(f"'requestContext.{name}' must be a whole number from {lowest} to {highest}.")
    return whole


def harness_of(request: object) -> Harness:
    """The harness members of `requestContext` (§3) as parse options.

    They are read here, in the driver, and never by the library from a wire request.
    """
    context: object = request.get("requestContext") if is_record(request) else None
    if context is None:
        return Harness(options=ParseOptions(), count_mode=False)
    if not is_record(context):
        raise malformed("'requestContext' must be a JSON object or null.")
    return _harness_from(context)


def _harness_from(context: Obj) -> Harness:
    mode = context.get("compileMode")
    if mode is not None and mode != "count":
        raise malformed(f"'requestContext.compileMode' {str(mode)[:32]!r} is not supported.")
    now = _now(context.get("now"))
    default_page_size = _whole(context.get("defaultPageSize"), "defaultPageSize", 1, _MAX_SAFE_INTEGER)
    max_query_time_ms = _whole(context.get("maxQueryTimeMs"), "maxQueryTimeMs", 1, _INT32_MAX)
    options = ParseOptions(
        default_page_size=default_page_size,
        allow_unbounded_rows=context.get("allowUnboundedRows") is True,
        now=None if now is None else (lambda: now),
    )
    return Harness(options=options, count_mode=mode == "count", max_query_time_ms=max_query_time_ms)
