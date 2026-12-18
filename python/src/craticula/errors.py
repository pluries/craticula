from __future__ import annotations

from typing import Literal

ErrorKind = Literal["UnknownField", "Unsupported", "InvalidRequest", "InvalidSchema", "LimitExceeded"]

UNKNOWN_FIELD: ErrorKind = "UnknownField"
UNSUPPORTED: ErrorKind = "Unsupported"
INVALID_REQUEST: ErrorKind = "InvalidRequest"
INVALID_SCHEMA: ErrorKind = "InvalidSchema"
LIMIT_EXCEEDED: ErrorKind = "LimitExceeded"

#: The stage that refused a request, in the vocabulary of the spec's `rejection.schema.json`.
RejectedAt = Literal["allowlist", "resourceLimits", "typeCoercion", "requestParsing"]

ALLOWLIST: RejectedAt = "allowlist"
RESOURCE_LIMITS: RejectedAt = "resourceLimits"
TYPE_COERCION: RejectedAt = "typeCoercion"
REQUEST_PARSING: RejectedAt = "requestParsing"

RejectionReason = Literal[
    "unknown-field",
    "field-not-filterable",
    "max-depth-exceeded",
    "max-leaves-exceeded",
    "max-in-values-exceeded",
    "max-page-size-exceeded",
    "uncoercible-value",
    "unknown-operator",
    "duplicate-output-name",
    "malformed-request",
]


class CompileError(Exception):
    """A request or schema the compiler refuses.

    The kind is a free label for the runner's report; the message says why. A refusal that the spec's rejection vocabulary names
    also carries the stage (`rejected_at`) and the `reason`.
    """

    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        rejected_at: RejectedAt | None = None,
        reason: RejectionReason | None = None,
    ) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
        self.rejected_at: RejectedAt | None = rejected_at
        self.reason: RejectionReason | None = reason
