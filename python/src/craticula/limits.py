from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

MAX_SAFE_INTEGER = 9_007_199_254_740_991


@dataclass(frozen=True)
class Limits:
    """SEC-3's resource limits. Every limit is configurable and none can be switched off: a value that is not a positive integer is refused."""

    max_depth: int = 8
    max_leaves: int = 64
    max_in_values: int = 1000
    max_page_size: int = 1000
    max_set_values_results: int = 10000
    default_set_values_results: int = 1000
    max_query_time_ms: int | None = None

    def __post_init__(self) -> None:
        for name, value in vars(self).items():
            if value is None and name == "max_query_time_ms":
                continue
            if type(value) is not int or not 0 < value <= MAX_SAFE_INTEGER:
                raise ValueError(f"The limit '{name}' must be a positive integer.")


DEFAULT_LIMITS = Limits()

_NAMES = {
    "maxDepth": "max_depth",
    "maxLeaves": "max_leaves",
    "maxInValues": "max_in_values",
    "maxPageSize": "max_page_size",
    "maxSetValuesResults": "max_set_values_results",
    "defaultSetValuesResults": "default_set_values_results",
    "maxQueryTimeMs": "max_query_time_ms",
}


def create_limits(overrides: Mapping[str, object] | None = None) -> Limits:
    """The host's limits: the defaults, with any override that is a positive integer (by its spec name, such as `maxDepth`). Refuses anything else, at start."""
    values: dict[str, int] = {}
    for name, value in (overrides or {}).items():
        attribute = _NAMES.get(name)
        if attribute is None:
            raise ValueError(f"Unknown limit '{name}'.")
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > MAX_SAFE_INTEGER:
            raise ValueError(f"The limit '{name}' must be a positive integer (SEC-3: a limit can be changed but not switched off), not {value!r}.")
        values[attribute] = value
    return Limits(**values)
