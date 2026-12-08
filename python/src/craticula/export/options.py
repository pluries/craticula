from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ..schema import FieldFormat

KNOWN = ("delimiter", "bom", "headerRow", "decimalSeparator", "hardenFormulaInjection")
_NAMES = {"\t": "\\t", "\r": "\\r", "\n": "\\n"}


class CsvWriterError(Exception):
    """A refusal of the writer's settings, a cell or a column, raised before the first byte where the settings allow it."""


@dataclass(frozen=True)
class CsvOptions:
    delimiter: str
    bom: bool
    header_row: bool
    decimal_separator: str
    #: EXP-6: prefix a text cell that starts with a formula character. On by default; only the host can turn it off.
    harden_formula_injection: bool = True


@dataclass(frozen=True)
class CsvColumn:
    col_id: str
    header: str
    #: The field's declared type: string, int64, double, boolean, decimal, date or datetime.
    type: str
    #: EXP-5: the field's own date pattern and decimal separator.
    format: FieldFormat | None = None


def describe(character: str) -> str:
    return _NAMES.get(character, character)


def utf16_length(text: str) -> int:
    """The length in UTF-16 code units, as the C# and TypeScript writers count (a lone surrogate counts as one)."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def single_character(value: object, name: str) -> str:
    """One UTF-16 code unit, as the C# and TypeScript writers count: a character outside the basic plane is two and is refused."""
    if not isinstance(value, str) or utf16_length(value) != 1:
        raise CsvWriterError(f"'{name}' must be exactly one character.")
    return value


def _flag(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise CsvWriterError(f"'{name}' must be true or false.")
    return value


def _is_quoting_character(character: str) -> bool:
    return character in ('"', "\r", "\n")


def resolve_options(export_format: str, config: Mapping[str, Any] | None = None) -> CsvOptions:
    """EXP-4: the settings for an export format with the host's overrides, validated (the decimal separator may not be the delimiter, EXP-5)."""
    settings = {} if config is None else config
    for key in settings:
        if key not in KNOWN:
            raise CsvWriterError(f"The writer setting '{str(key)[:64]}' is not one of {', '.join(KNOWN)}.")
    preset = "\t" if export_format == "tsv" else ","
    options = CsvOptions(
        delimiter=single_character(settings["delimiter"], "delimiter") if "delimiter" in settings else preset,
        bom=_flag(settings["bom"], "bom") if "bom" in settings else True,
        header_row=_flag(settings["headerRow"], "headerRow") if "headerRow" in settings else True,
        decimal_separator=single_character(settings["decimalSeparator"], "decimalSeparator") if "decimalSeparator" in settings else ".",
        harden_formula_injection=_flag(settings["hardenFormulaInjection"], "hardenFormulaInjection") if "hardenFormulaInjection" in settings else True,
    )
    validate_options(options)
    return options


def validate_options(options: CsvOptions) -> None:
    """The file-wide rules, run by `resolve_options` and again by the writer, so options built by hand are held to them before the first byte."""
    for name, value in (("delimiter", options.delimiter), ("decimal separator", options.decimal_separator)):
        if utf16_length(value) != 1:
            raise CsvWriterError(f"The {name} must be exactly one character.")
        if _is_quoting_character(value):
            raise CsvWriterError(f"The {name} '{describe(value)}' is one of the characters RFC 4180 quoting is built on (a quote, CR, LF).")
    if options.decimal_separator == options.delimiter:
        raise CsvWriterError(
            f"EXP-5: the decimal separator and the delimiter are both '{describe(options.delimiter)}': every fractional number would be written as a quoted string where a number belongs."
        )


def check_columns(options: CsvOptions, columns: list[CsvColumn], validate_pattern: Callable[[str], object]) -> None:
    """EXP-5: a per-field decimal separator is held to the same rule as the file-wide one, and a field's date pattern must be applicable."""
    validate_options(options)
    if not columns:
        raise CsvWriterError("EXP-1(b): the export resolves to no columns at all: a file with no columns is a file of blank lines.")
    for column in columns:
        if column.format is None:
            continue
        if column.format.date_pattern is not None:
            validate_pattern(column.format.date_pattern)
        separator = column.format.decimal_separator
        if separator is None:
            continue
        if separator == options.delimiter:
            raise CsvWriterError(
                f"EXP-5: field '{column.col_id[:64]}' declares the decimal separator '{describe(separator)}', which is also the delimiter: "
                "every fractional number in that column would be written as a quoted string."
            )
        if utf16_length(separator) != 1 or _is_quoting_character(separator):
            raise CsvWriterError(f"EXP-5: field '{column.col_id[:64]}' declares a decimal separator that is not one character or is a quote, CR or LF.")
