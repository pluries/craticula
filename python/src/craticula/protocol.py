from __future__ import annotations

from dataclasses import dataclass

from .compiler import compile_request
from .errors import CompileError
from .jsonio import JsonError, read_json, write_json

#: The spec version this driver targets (`spec/VERSION`); a test keeps the two equal.
SPEC_VERSION = "1.0.0"
MIN_PYTHON = (3, 11)

_NO_ID = "it is not a JSON object with a readable string 'id'"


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


def answer_for(line: str) -> Outcome:
    """One request line to one protocol line, or the reason the line cannot be answered because it has no id to echo (§2.4)."""
    try:
        request = read_json(line)
    except JsonError as error:
        return Unanswerable(f"it is not JSON, or the strict reader refused it ({error})")
    if not isinstance(request, dict):
        return Unanswerable(_NO_ID)
    request_id = request.get("id")
    if not isinstance(request_id, str):
        return Unanswerable(_NO_ID)

    kind = request.get("kind")
    if kind is not None and kind != "compile":
        return _error_line(request_id, "Unsupported", f"The request kind '{str(kind)[:64]}' is not supported by this driver.")
    if request.get("backend") != "postgres":
        return _error_line(request_id, "Unsupported", f"The backend '{str(request.get('backend'))[:64]}' is not one this driver declares (postgres).")
    try:
        artifact = compile_request(request.get("schema"), request.get("agGridRequest"))
    except CompileError as error:
        return _error_line(request_id, error.kind, error.message)
    except Exception as error:  # a defect must still be answered, never crash the session
        return _error_line(request_id, type(error).__name__, str(error))
    return Answer(write_json({"id": request_id, "artifact": artifact.to_json_value()}))
