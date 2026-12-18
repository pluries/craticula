from __future__ import annotations


def escape_search_regex(value: str) -> str:
    """OSE-12: every ASCII character outside letters and digits is backslash-escaped in a term-level regular expression."""
    parts = []
    for character in value:
        code = ord(character)
        alphanumeric = 48 <= code <= 57 or 65 <= code <= 90 or 97 <= code <= 122
        parts.append("\\" + character if code <= 0x7F and not alphanumeric else character)
    return "".join(parts)


def escape_wildcard(value: str) -> str:
    """SEM-7: `\\`, `*` and `?` are the wildcard query's special characters."""
    return "".join("\\" + character if character in ("\\", "*", "?") else character for character in value)
