from __future__ import annotations

from .dialect import Dialect, Param


class ParameterBag:
    """The ordered bound values of one query. The placeholder is the dialect's, numbered by binding order."""

    def __init__(self, dialect: Dialect) -> None:
        self._dialect = dialect
        self.values: list[Param] = []

    def bind(self, value: Param) -> str:
        ordinal = len(self.values)
        self.values.append(value)
        return self._dialect.placeholder(ordinal)
