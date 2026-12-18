from __future__ import annotations


def escape_pattern(value: str, escape_character: str) -> str:
    """SEM-7: escapes the escape character, `%` and `_` in a value used inside a LIKE pattern."""
    return "".join(escape_character + character if character in (escape_character, "%", "_") else character for character in value)


def escape_pattern_with_bracket(value: str, escape_character: str) -> str:
    """SQL-5: as `escape_pattern`, and a left bracket too, for an engine whose LIKE reads `[...]` as a character class."""
    return escape_pattern(value, escape_character).replace("[", escape_character + "[")
