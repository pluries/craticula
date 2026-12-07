from __future__ import annotations

from .errors import INVALID_SCHEMA, CompileError
from .sort import Direction, Nulls

#: The case-insensitive collation of the PostgreSQL dialect (SEM-1), the same name the fixtures pin.
CASE_INSENSITIVE_COLLATION = "craticula_ci"

Parameter = str | int | float | bool


def quote_identifier(name: str) -> str:
    """Quotes an identifier. The only function that puts a schema-declared name into SQL text.

    A double quote is doubled, and a NUL is refused because PostgreSQL cannot hold one.
    """
    if "\u0000" in name:
        raise CompileError(INVALID_SCHEMA, "An identifier cannot contain a NUL character.")
    return '"' + name.replace('"', '""') + '"'


def render_sort_key(column: str, direction: Direction, nulls: Nulls, insensitive: bool) -> str:
    """SEM-1 and SEM-3: collation (text only), direction, then an explicit null position, never the engine's default."""
    collation = f" COLLATE {CASE_INSENSITIVE_COLLATION}" if insensitive else ""
    return f"{column}{collation} {'ASC' if direction == 'asc' else 'DESC'} NULLS {'FIRST' if nulls == 'first' else 'LAST'}"


class ParameterBag:
    """The bound parameter bag: values are never spelled into the text, only their `$n` placeholder is."""

    def __init__(self) -> None:
        self.values: list[Parameter] = []

    def bind(self, value: Parameter) -> str:
        self.values.append(value)
        return f"${len(self.values)}"


def render_paging(limit: int, offset: int, parameters: ParameterBag) -> str:
    """`LIMIT $n OFFSET $m`, the limit bound first, as the fixtures pin."""
    limit_placeholder = parameters.bind(limit)
    offset_placeholder = parameters.bind(offset)
    return f"LIMIT {limit_placeholder} OFFSET {offset_placeholder}"
