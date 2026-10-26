"""Fixed, user-safe Graph error codes (ADR-20261026-errors-logging)."""

from __future__ import annotations

from typing import Final, Literal

ErrorCode = Literal[
    "auth_required",
    "forbidden",
    "not_found",
    "throttled",
    "timeout",
    "graph_error",
    "invalid_input",
]

_MESSAGES: Final[dict[str, str]] = {
    "auth_required": "Authentication required; sign in again.",
    "forbidden": "Access to this resource is forbidden.",
    "not_found": "The requested resource was not found.",
    "throttled": "Microsoft Graph is throttling requests; try again later.",
    "timeout": "The request to Microsoft Graph timed out.",
    "graph_error": "Microsoft Graph returned an error.",
    "invalid_input": "Invalid input.",
}


class GraphError(Exception):
    """A Graph failure with a fixed code. Never carries response bodies or tokens."""

    def __init__(self, code: ErrorCode, request_id: str | None = None) -> None:
        self.code: ErrorCode = code
        self.request_id = request_id
        message = _MESSAGES[code]
        if request_id:
            message = f"{message} (request-id: {request_id})"
        super().__init__(message)
        self.message = message

    def __repr__(self) -> str:
        return f"GraphError(code={self.code!r}, request_id={self.request_id!r})"
