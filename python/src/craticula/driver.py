from __future__ import annotations

import io
import sys
from typing import BinaryIO, TextIO

from .jsonio import MAX_LENGTH
from .protocol import Answer, answer_for, hello_line


def _encode(line: str) -> bytes:
    """One protocol line as UTF-8. A lone surrogate (a JSON escape such as `\\udc00`) cannot be UTF-8, so it is written back as the escape it came from."""
    return (line + "\n").encode("utf-8", errors="backslashreplace")


_MAX_LINE_BYTES = MAX_LENGTH * 4 + 4  # the longest legal line in UTF-8; reading stops here, so an endless line never fills memory


def _read_line(stdin: BinaryIO) -> bytes:
    """One line, at most `_MAX_LINE_BYTES` long; the rest of a longer line is read and dropped, and the kept prefix is refused by the reader."""
    raw = stdin.readline(_MAX_LINE_BYTES + 1)
    if len(raw) > _MAX_LINE_BYTES and not raw.endswith(b"\n"):
        while True:
            rest = stdin.readline(65536)
            if rest == b"" or rest.endswith(b"\n"):
                break
    return raw


def run(stdin: BinaryIO, stdout: BinaryIO, stderr: TextIO) -> int:
    """The loop of `spec/conformance-runner.md` §8 over JSON Lines. stdout carries protocol lines only; diagnostics go to stderr."""
    stdout.write(_encode(hello_line()))
    stdout.flush()
    number = 0
    while True:
        raw = _read_line(stdin)
        if raw == b"":
            break
        number += 1
        try:
            line = raw.decode("utf-8").rstrip("\r\n")
        except UnicodeDecodeError:
            stderr.write(f"Craticula Python driver: request line {number} is not valid UTF-8.\n")
            return 1
        if line.strip() == "":
            continue
        outcome = answer_for(line)
        if not isinstance(outcome, Answer):
            stderr.write(f"Craticula Python driver: request line {number} cannot be answered: {outcome.reason}.\n")
            return 1
        stdout.write(_encode(outcome.line))
        stdout.flush()
    return 0


def main() -> int:
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(errors="backslashreplace")
    return run(sys.stdin.buffer, sys.stdout.buffer, sys.stderr)
