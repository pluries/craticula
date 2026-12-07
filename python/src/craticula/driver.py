from __future__ import annotations

import sys
from typing import BinaryIO, TextIO

from .protocol import Answer, answer_for, hello_line


def run(stdin: BinaryIO, stdout: BinaryIO, stderr: TextIO) -> int:
    """The loop of `spec/conformance-runner.md` §8 over JSON Lines. stdout carries protocol lines only; diagnostics go to stderr."""
    stdout.write((hello_line() + "\n").encode("utf-8"))
    stdout.flush()
    for number, raw in enumerate(stdin, start=1):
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
        stdout.write((outcome.line + "\n").encode("utf-8"))
        stdout.flush()
    return 0


def main() -> int:
    return run(sys.stdin.buffer, sys.stdout.buffer, sys.stderr)
