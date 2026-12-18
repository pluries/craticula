"""The date-pattern subset (D-004): the .NET custom tokens `yy`, `yyyy`, `M`, `MM`, `d`, `dd`, `H`, `HH`, `m`, `mm`, `s`, `ss`, runs of `f` and `F` (up to
seven), quoted literals, backslash escapes and the separators `/ - : . , space T`. Anything else is a pattern no formatter can apply."""

from __future__ import annotations

from dataclasses import dataclass

from .options import CsvWriterError

_TOKENS = frozenset({"yy", "yyyy", "M", "MM", "d", "dd", "H", "HH", "m", "mm", "s", "ss"})
_SEPARATORS = frozenset({"/", "-", ":", ".", ",", " ", "T"})


@dataclass(frozen=True)
class DateParts:
    year: int
    month: int
    day: int
    hour: int
    minute: int
    second: int
    #: The fraction digits as written, without the point.
    fraction: str


#: A pattern part: ("literal", text) or ("token", text).
PatternPart = tuple[str, str]


def _invalid(pattern: str, why: str) -> CsvWriterError:
    return CsvWriterError(f"EXP-5: the date pattern '{pattern[:64]}' is one no formatter can apply ({why}).")


def _quoted(pattern: str, start: int) -> tuple[str, int]:
    close = pattern.find("'", start + 1)
    if close < 0:
        raise _invalid(pattern, "an unterminated quoted literal")
    text = pattern[start + 1 : close]
    if "\\" in text:
        raise _invalid(pattern, "a backslash inside a quoted literal")
    return text, close + 1


def _run(pattern: str, start: int) -> str:
    end = start
    while end < len(pattern) and pattern[end] == pattern[start]:
        end += 1
    return pattern[start:end]


def _is_token(text: str) -> bool:
    return text in _TOKENS or (text[0] in ("f", "F") and len(text) <= 7)


def parse_date_pattern(pattern: str) -> list[PatternPart]:
    """Reads a pattern once: an empty pattern and any letter outside the subset are refused."""
    if len(pattern) == 0:
        raise _invalid(pattern, "an empty pattern is .NET's alias for the general format")
    if pattern.strip() == "":
        raise _invalid(pattern, "a blank pattern would write nothing for every date")
    if len(pattern) == 1:
        raise _invalid(pattern, "a one-character pattern is a .NET standard format, not a custom one")
    parts: list[PatternPart] = []
    at = 0
    while at < len(pattern):
        character = pattern[at]
        if character == "'":
            literal, at = _quoted(pattern, at)
            parts.append(("literal", literal))
        elif character == "\\" and at + 1 < len(pattern):
            parts.append(("literal", pattern[at + 1]))
            at += 2
        elif character in _SEPARATORS:
            parts.append(("literal", character))
            at += 1
        else:
            text = _run(pattern, at)
            if not _is_token(text):
                raise _invalid(pattern, f"'{text[:16]}' is not a supported token")
            parts.append(("token", text))
            at += len(text)
    return parts


def _two(value: int) -> str:
    return str(value).rjust(2, "0")


def _field_text(token: str, parts: DateParts) -> str:
    letter = token[0]
    if letter == "y":
        return _two(parts.year % 100) if token == "yy" else str(parts.year).rjust(4, "0")
    if letter == "M":
        return str(parts.month) if token == "M" else _two(parts.month)
    if letter == "d":
        return str(parts.day) if token == "d" else _two(parts.day)
    if letter == "H":
        return str(parts.hour) if token == "H" else _two(parts.hour)
    if letter == "m":
        return str(parts.minute) if token == "m" else _two(parts.minute)
    if letter == "s":
        return str(parts.second) if token == "s" else _two(parts.second)
    digits = parts.fraction.ljust(len(token), "0")[: len(token)]
    return digits.rstrip("0") if token.startswith("F") else digits


def format_date_pattern(parts: list[PatternPart], date: DateParts) -> str:
    """Applies a parsed pattern. A run of `F` drops its trailing zeros, and the point before it when nothing is left."""
    text = ""
    for kind, value in parts:
        if kind == "literal":
            text += value
            continue
        field = _field_text(value, date)
        if field == "" and value.startswith("F") and text.endswith("."):
            text = text[:-1]
        text += field
    return text
