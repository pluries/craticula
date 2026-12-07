from __future__ import annotations

import json
from dataclasses import dataclass

from .compiler import compile_request
from .errors import INVALID_REQUEST, UNSUPPORTED, CompileError
from .jsonio import JsonError, read_json, write_json

#: The spec version this driver targets (`spec/VERSION`); a test keeps the two equal.
SPEC_VERSION = "1.0.0"
MIN_PYTHON = (3, 11)

_NO_ID = "it is not a JSON object with a readable string 'id'"
_LEADING_SCAN = 2048


@dataclass(frozen=True)
class Answer:
    line: str


@dataclass(frozen=True)
class Unanswerable:
    reason: str


Outcome = Answer | Unanswerable


def hello_line() -> str:
    """The first line a driver prints (`spec/conformance-runner.md` §2.1)."""
    return write_json({"hello": {"impl": "python", "specVersion": SPEC_VERSION, "backends": ["postgres"]}})


def _error_line(request_id: str, kind: str, message: str) -> Answer:
    return Answer(write_json({"id": request_id, "error": {"kind": kind, "message": message}}))


def _skip_space(text: str, at: int) -> int:
    while at < len(text) and text[at] in " \t\n\r":
        at += 1
    return at


def _string_end(text: str, start: int) -> int:
    """The index after the string literal that opens at `start`, or -1 when it is not one or holds a raw control character."""
    if text[start : start + 1] != '"':
        return -1
    at = start + 1
    while at < len(text):
        character = text[at]
        if character == '"':
            return at + 1
        if character < " ":
            return -1
        at += 2 if character == "\\" else 1
    return -1


def _recover_id(line: str) -> str | None:
    """The id of a refused line, when the line opens `{"id": "<string>"` as the runner writes it (§2.2)."""
    text = line[:_LEADING_SCAN]
    at = _skip_space(text, 0)
    if text[at : at + 1] != "{":
        return None
    at = _skip_space(text, at + 1)
    if not text.startswith('"id"', at):
        return None
    at = _skip_space(text, at + 4)
    if text[at : at + 1] != ":":
        return None
    start = _skip_space(text, at + 1)
    end = _string_end(text, start)
    if end < 0:
        return None
    try:
        recovered = json.loads(text[start:end])
    except ValueError:
        return None
    return recovered if isinstance(recovered, str) else None


def answer_for(line: str) -> Outcome:
    """One request line to one protocol line, or the reason the line cannot be answered because it has no id to echo (§2.4)."""
    try:
        request = read_json(line)
    except JsonError as error:
        recovered = _recover_id(line)
        if recovered is None:
            return Unanswerable(f"it is not JSON, or the strict reader refused it and it opens with no id ({error})")
        return _error_line(recovered, INVALID_REQUEST, f"The request line was refused: {error}.")
    if not isinstance(request, dict):
        return Unanswerable(_NO_ID)
    request_id = request.get("id")
    if not isinstance(request_id, str):
        return Unanswerable(_NO_ID)

    kind = request.get("kind")
    if kind is not None and kind != "compile":
        return _error_line(request_id, UNSUPPORTED, f"The request kind '{str(kind)[:64]}' is not supported by this driver.")
    if request.get("backend") != "postgres":
        return _error_line(request_id, UNSUPPORTED, f"The backend '{str(request.get('backend'))[:64]}' is not one this driver declares (postgres).")
    try:
        artifact = compile_request(request.get("schema"), request.get("agGridRequest"))
    except CompileError as error:
        return _error_line(request_id, error.kind, error.message)
    except Exception as error:  # a defect must still be answered, never crash the session
        return _error_line(request_id, type(error).__name__, str(error))
    return Answer(write_json({"id": request_id, "artifact": artifact.to_json_value()}))
