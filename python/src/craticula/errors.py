from __future__ import annotations

from typing import Literal

ErrorKind = Literal["UnknownField", "Unsupported", "InvalidRequest", "InvalidSchema", "LimitExceeded"]

UNKNOWN_FIELD: ErrorKind = "UnknownField"
UNSUPPORTED: ErrorKind = "Unsupported"
INVALID_REQUEST: ErrorKind = "InvalidRequest"
INVALID_SCHEMA: ErrorKind = "InvalidSchema"
LIMIT_EXCEEDED: ErrorKind = "LimitExceeded"


class CompileError(Exception):
    """A request or schema the compiler refuses. The kind is a free label for the runner's report; the message says why."""

    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
