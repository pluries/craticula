from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from .format import format_cell
from .options import CsvColumn, CsvOptions, check_columns
from .pattern import parse_date_pattern

Row = Mapping[str, Any]
Sink = Callable[[bytes], None]
#: The abort hook (EXP-7): returns the reason to raise, or None while the export may go on.
Abort = Callable[[], BaseException | None]

_TRIGGERS = frozenset({"=", "+", "-", "@", "\t", "\r"})
_BOM = b"\xef\xbb\xbf"
_RECORD_END = "\r\n"


def _harden(text: str, enabled: bool) -> str:
    """EXP-6: prefixes a field that starts with a formula character, on the field text and before quoting."""
    return "'" + text if enabled and text != "" and text[0] in _TRIGGERS else text


def _quote(text: str, delimiter: str) -> str:
    """EXP-4: RFC 4180 quoting by the configured delimiter."""
    needs = delimiter in text or '"' in text or "\r" in text or "\n" in text
    return '"' + text.replace('"', '""') + '"' if needs else text


def _field(text: str, options: CsvOptions, hardened: bool) -> str:
    return _quote(_harden(text, hardened and options.harden_formula_injection), options.delimiter)


def _header_record(columns: list[CsvColumn], options: CsvOptions) -> str:
    return options.delimiter.join(_field(column.header, options, True) for column in columns) + _RECORD_END


def _data_record(row: Row, columns: list[CsvColumn], options: CsvOptions) -> str:
    fields = []
    for column in columns:
        formatted = format_cell(row.get(column.col_id), column, options)
        fields.append(_field(formatted.text, options, not formatted.machine))
    return options.delimiter.join(fields) + _RECORD_END


def _utf8(text: str) -> bytes:
    """UTF-8 as the C# and TypeScript writers write it: a lone surrogate becomes U+FFFD, never an error."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode("utf-8")


def _stop_if_aborted(abort: Abort | None) -> None:
    reason = None if abort is None else abort()
    if reason is not None:
        raise reason


def write_csv(rows: Iterable[Row], columns: list[CsvColumn], options: CsvOptions, sink: Sink, abort: Abort | None = None) -> int:
    """Writes rows as a CSV or TSV file to a sink and returns the number of data rows written.

    The settings are checked before the first byte; a row is written as it arrives and never kept; the abort hook (EXP-7) stops the
    export and its reason is raised.
    """
    check_columns(options, columns, parse_date_pattern)
    _stop_if_aborted(abort)
    if options.bom:
        sink(_BOM)
    if options.header_row:
        sink(_utf8(_header_record(columns, options)))
    count = 0
    for row in rows:
        _stop_if_aborted(abort)
        sink(_utf8(_data_record(row, columns, options)))
        count += 1
    return count


def write_csv_to_buffer(rows: Iterable[Row], columns: list[CsvColumn], options: CsvOptions) -> bytes:
    """The same file as one buffer, for a caller that holds its rows (the conformance driver): no sink, no abort hook."""
    chunks: list[bytes] = []
    write_csv(rows, columns, options, chunks.append)
    return b"".join(chunks)
