"""Logging setup: stderr only, redaction of secrets on every record."""

from __future__ import annotations

import logging
import os
import re
import sys
from typing import Final

REDACTED: Final = "[REDACTED]"

_PATTERNS: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    # Authorization header (any scheme), whole value.
    (re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?)[^'\"\r\n,}]+"), r"\1" + REDACTED),
    # Bearer tokens anywhere.
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer " + REDACTED),
    # JWT-shaped strings (header.payload[.signature]).
    (
        re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]*)?"),
        REDACTED,
    ),
    # OAuth params in query strings, form bodies, JSON or reprs.
    (
        re.compile(
            r"(?i)((?<![A-Za-z0-9_])(?:access_token|refresh_token|id_token|code)"
            r"['\"]?\s*[:=]\s*['\"]?)[^&\s'\",}]+"
        ),
        r"\1" + REDACTED,
    ),
)

QUIET_LOGGERS: Final = ("httpx2", "httpcore2", "msal")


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
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


def setup_logging(level: str | None = None) -> logging.Handler:
    """Configure the ``hoot`` root logging: stderr, redacted, noisy libs at WARNING."""
    raw = (level or os.environ.get("HOOT_LOG_LEVEL") or "WARNING").upper()
    resolved = logging.getLevelNamesMapping().get(raw, logging.WARNING)

    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(RedactionFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_hoot", False):
            root.removeHandler(existing)
    handler._hoot = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(resolved)

    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    return handler
