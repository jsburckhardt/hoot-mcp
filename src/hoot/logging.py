"""Logging setup: stderr only, redaction of secrets on every record."""

from __future__ import annotations

import logging
import os
import re
import sys
from typing import Final

REDACTED: Final = "[REDACTED]"

_SECRET_KEYS: Final = (
    r"access_token|refresh_token|id_token|client_secret|client_info|session_state"  # noqa: S105
    r"|code_verifier|token"  # Google: PKCE verifier, revoke form ``token=``
)

_PATTERNS: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    # Authorization header (any scheme): value up to end of line or closing quote.
    (re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)[^'\"\r\n]+"), r"\1" + REDACTED),
    # Bearer tokens anywhere.
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer " + REDACTED),
    # JWT-shaped strings (header.payload[.signature]).
    (
        re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]*)?"),
        REDACTED,
    ),
    # OAuth secrets in query strings, form bodies, JSON or reprs.
    (
        re.compile(
            rf"(?i)((?<![A-Za-z0-9_])(?:{_SECRET_KEYS})['\"]?\s*[:=]\s*['\"]?)[^&\s'\",}}]+"
        ),
        r"\1" + REDACTED,
    ),
    # Google token shapes (ADR-20261102-google-oauth): access ``ya29.``, refresh
    # ``1//`` (or URL-encoded ``1%2F%2F``), desktop client secret ``GOCSPX-``,
    # authorization code ``4/`` (or ``4%2F``, as pasted from an encoded redirect).
    (re.compile(r"\bya29\.[A-Za-z0-9_\-.]+"), REDACTED),
    (re.compile(r"(?i)(?<![A-Za-z0-9_/%])1(?://|%2F%2F)[A-Za-z0-9_\-]+"), REDACTED),
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_\-]+"), REDACTED),
    (re.compile(r"(?i)(?<![A-Za-z0-9_/%])4(?:/|%2F)[A-Za-z0-9_\-]{8,}"), REDACTED),
    # Auth code only in query/form (?code= / &code=) or JSON ("code": "...") context.
    (re.compile(r"([?&]code=)[^&\s'\"#]+"), r"\1" + REDACTED),
    (re.compile(r"(\"code\"\s*:\s*\")[^\"]+"), r"\1" + REDACTED),
)

HOOT_LOGGER: Final = "hoot"
QUIET_LOGGERS: Final = ("httpx2", "httpcore2", "msal", "mcp", "asyncio")


def redact(text: str) -> str:
    """Return ``text`` with tokens, auth codes and Authorization values removed."""
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class RedactionFilter(logging.Filter):
    """Render the record message (and exception text) then redact it in place."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - malformed record args
            message = str(record.msg)
        record.msg = redact(message)
        record.args = None
        if record.exc_info:
            formatter = logging.Formatter()
            record.exc_text = redact(formatter.formatException(record.exc_info))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


def _ensure_filter(handler: logging.Handler) -> None:
    if not any(isinstance(f, RedactionFilter) for f in handler.filters):
        handler.addFilter(RedactionFilter())


def quiet_third_party() -> None:
    """Pin :data:`QUIET_LOGGERS` to WARNING (httpx2 logs full request URLs at INFO)."""
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def setup_logging(level: str | None = None) -> logging.Handler:
    """Configure logging: stderr handler on root (WARNING); ``hoot`` at HOOT_LOG_LEVEL.

    Every root handler (including pre-existing ones) gets a :class:`RedactionFilter`.
    Third-party loggers in :data:`QUIET_LOGGERS` are pinned to WARNING.
    """
    raw = (level or os.environ.get("HOOT_LOG_LEVEL") or "WARNING").upper()
    resolved = logging.getLevelNamesMapping().get(raw, logging.WARNING)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler._hoot = True  # type: ignore[attr-defined]

    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_hoot", False):
            root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    for existing in root.handlers:
        _ensure_filter(existing)

    hoot = logging.getLogger(HOOT_LOGGER)
    hoot.setLevel(resolved)
    for existing in hoot.handlers:
        _ensure_filter(existing)

    quiet_third_party()
    return handler
