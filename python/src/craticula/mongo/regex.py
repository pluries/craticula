from __future__ import annotations


def escape_regex(value: str) -> str:
    """MDB-11: every ASCII character outside `[A-Za-z0-9]` is backslash-escaped; a non-ASCII character is left alone."""
    parts = []
    for character in value:
        code = ord(character)
        plain = code >= 0x80 or 48 <= code <= 57 or 65 <= code <= 90 or 97 <= code <= 122
        parts.append(character if plain else "\\" + character)
    return "".join(parts)
