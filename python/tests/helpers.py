from __future__ import annotations

from typing import Any

from craticula.agrid.request import ParsedRequest, ParseOptions, parse_request
from craticula.errors import CompileError
from craticula.jsonio import read_json
from craticula.schema import GridSchema, parse_schema


def field(field_type: str = "string", **extra: Any) -> dict[str, Any]:
    return {"type": field_type, "physical": {"sql": {"column": extra.pop("column", "c")}}, **extra}


def make_schema(fields: dict[str, Any] | None = None, **top: Any) -> GridSchema:
    declared = fields or {
        "id": field("int64", column="id"),
        "name": field("string", column="name", groupable=True, aggregatable=["count"]),
        "age": field("int64", column="age", aggregatable=["sum", "min", "max", "avg", "count"]),
        "born": field("date", column="born"),
        "seen": field("datetime", column="seen"),
        "active": field("boolean", column="active"),
        "price": field("decimal", column="price"),
        "score": field("double", column="score"),
        "secret": field("string", column="secret", filterable=False, exportable=False, sortable=False),
    }
    return parse_schema({"mode": "strict", "source": "t", "stableKey": "id", "fields": declared, **top})


def request(**extra: Any) -> dict[str, Any]:
    return {"startRow": 0, "endRow": 100, **extra}


def parse(extra: dict[str, Any], schema: GridSchema | None = None, options: ParseOptions | None = None) -> ParsedRequest:
    """Parses a request after a round trip through the strict reader, as a line from the runner would be."""
    import json

    read = read_json(json.dumps(request(**extra)))
    return parse_request(read, schema or make_schema(), options)


def pair_of(action: Any) -> tuple[str | None, str | None]:
    """The (rejectedAt, reason) of the refusal an action raises, or (None, None) when it raises nothing."""
    try:
        action()
    except CompileError as error:
        return error.rejected_at, error.reason
    return None, None


MALFORMED = ("requestParsing", "malformed-request")
UNKNOWN_OPERATOR = ("requestParsing", "unknown-operator")
UNCOERCIBLE = ("typeCoercion", "uncoercible-value")
UNKNOWN_FIELD = ("allowlist", "unknown-field")
NOT_FILTERABLE = ("allowlist", "field-not-filterable")


class Sequence:
    """A small deterministic generator (xorshift64*) for the generated-input tests: the same seed gives the same inputs on every platform and Python."""

    def __init__(self, seed: int) -> None:
        self._state = (seed * 0x9E3779B97F4A7C15 + 1) & 0xFFFFFFFFFFFFFFFF or 1

    def _next(self) -> int:
        x = self._state
        x ^= x >> 12
        x ^= (x << 25) & 0xFFFFFFFFFFFFFFFF
        x ^= x >> 27
        self._state = x
        return (x * 0x2545F4914F6CDD1D) & 0xFFFFFFFFFFFFFFFF

    def random(self) -> float:
        return (self._next() >> 11) / float(1 << 53)

    def randint(self, low: int, high: int) -> int:
        return low + self._next() % (high - low + 1)

    def choice(self, items: "list[Any] | tuple[Any, ...]") -> Any:
        return items[self._next() % len(items)]

