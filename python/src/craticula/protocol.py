from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from dataclasses import dataclass

from .export.runner import ABSENT, writer_bytes
from .errors import INVALID_REQUEST, REQUEST_PARSING, UNSUPPORTED, CompileError
from .harness import harness_of
from .jsonio import JsonError, read_json, write_json
from .backends import BACKENDS
from .stages import check_request

#: The spec version this driver targets (`spec/VERSION`); a test keeps the two equal.
SPEC_VERSION = "1.0.0"
MIN_PYTHON = (3, 11)

_NO_ID = "it is not a JSON object with a readable string 'id'"
_LEADING_SCAN = 2048
_MAX_ID_LITERAL = 514
_MAX_KIND_LITERAL = 18
_MALFORMED = CompileError(INVALID_REQUEST, "", REQUEST_PARSING, "malformed-request")


@dataclass(frozen=True)
class Answer:
    line: str


@dataclass(frozen=True)
class Unanswerable:
    reason: str


Outcome = Answer | Unanswerable


def hello_line() -> str:
    """The first line a driver prints (`spec/conformance-runner.md` §2.1)."""
    return write_json({"hello": {"impl": "python", "specVersion": SPEC_VERSION, "backends": list(BACKENDS), "capabilities": ["rejection", "writer"]}})


def _error_line(request_id: str, kind: str, message: str, rejection: CompileError | None = None) -> Answer:
    error: dict[str, str] = {"kind": kind, "message": message}
    if rejection is not None and rejection.rejected_at is not None and rejection.reason is not None:
        error["rejectedAt"] = rejection.rejected_at
        error["reason"] = rejection.reason
    return Answer(write_json({"id": request_id, "error": error}))


def _rejection_answer(request_id: str, request: Mapping[str, object]) -> Answer:
    """A rejection request (§2.2): the stages every host runs; accepted when none refuses, else the refusal's stage and reason."""
    try:
        harness = harness_of(request.get("agGridRequest"))
        check_request(request.get("schema"), request.get("agGridRequest"), harness.options, harness.count_mode)
    except CompileError as error:
        return _error_line(request_id, error.kind, error.message, error)
    except Exception as error:  # a defect must still be answered, never crash the session
        return _error_line(request_id, type(error).__name__, str(error))
    return Answer(write_json({"id": request_id, "artifact": {"accepted": True}}))


def _writer_answer(request_id: str, request: Mapping[str, object]) -> Answer:
    """A writer request (§2.2): the bytes of the export file, base64 encoded."""
    try:
        data = writer_bytes(request.get("schema"), request.get("agGridRequest"), request.get("rowStream"), request.get("writerConfig", ABSENT))
    except CompileError as error:
        return _error_line(request_id, error.kind, error.message)
    except Exception as error:  # a defect must still be answered, never crash the session
        return _error_line(request_id, type(error).__name__, str(error))
    return Answer(write_json({"id": request_id, "bytes": base64.b64encode(data).decode("ascii")}))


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


def _read_literal(text: str, start: int, limit: int) -> tuple[str, int] | None:
    """The decoded string literal at `start` and the index after it, or None when it is not one, is longer than `limit` or does not decode."""
    end = _string_end(text, start)
    if end < 0 or end - start > limit:
        return None
    try:
        decoded = json.loads(text[start:end])
    except ValueError:
        return None
    return (decoded, end) if isinstance(decoded, str) else None


def _recover_leading(line: str) -> tuple[str, str | None] | None:
    """The id (and kind) of a line the strict reader refused, when the line opens `{"id": "<string>"[, "kind": "<string>"]` as the runner writes it (§2.2)."""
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
    identified = _read_literal(text, _skip_space(text, at + 1), _MAX_ID_LITERAL)
    if identified is None:
        return None
    request_id, end = identified
    at = _skip_space(text, end)
    if text[at : at + 1] != ",":
        return request_id, None
    at = _skip_space(text, at + 1)
    if not text.startswith('"kind"', at):
        return request_id, None
    at = _skip_space(text, at + 6)
    if text[at : at + 1] != ":":
        return request_id, None
    kind = _read_literal(text, _skip_space(text, at + 1), _MAX_KIND_LITERAL)
    return request_id, None if kind is None else kind[0]


def answer_for(line: str) -> Outcome:
    """One request line to one protocol line, or the reason the line cannot be answered because it has no id to echo (§2.4)."""
    try:
        request = read_json(line)
    except JsonError as error:
        recovered = _recover_leading(line)
        if recovered is None:
            return Unanswerable(f"it is not JSON, or the strict reader refused it and it opens with no id ({error})")
        return _error_line(recovered[0], INVALID_REQUEST, f"The request line was refused: {error}.", _MALFORMED if recovered[1] == "rejection" else None)
    if not isinstance(request, dict):
        return Unanswerable(_NO_ID)
    request_id = request.get("id")
    if not isinstance(request_id, str):
        return Unanswerable(_NO_ID)

    kind = request.get("kind")
    if kind == "rejection":
        return _rejection_answer(request_id, request)
    if kind == "writer":
        return _writer_answer(request_id, request)
    if kind is not None and kind != "compile":
        return _error_line(request_id, UNSUPPORTED, f"The request kind '{str(kind)[:64]}' is not supported by this driver.")
    backend = request.get("backend")
    compiler = BACKENDS.get(backend) if isinstance(backend, str) else None
    if compiler is None:
        return _error_line(request_id, UNSUPPORTED, f"The backend '{str(backend)[:64]}' is not one this driver declares ({', '.join(BACKENDS)}).")
    try:
        harness = harness_of(request.get("agGridRequest"))
        artifact = compiler(request.get("schema"), request.get("agGridRequest"), harness.options, harness.count_mode, harness.max_query_time_ms)
    except CompileError as error:
        return _error_line(request_id, error.kind, error.message)
    except Exception as error:  # a defect must still be answered, never crash the session
        return _error_line(request_id, type(error).__name__, str(error))
    return Answer(write_json({"id": request_id, "artifact": artifact}))
