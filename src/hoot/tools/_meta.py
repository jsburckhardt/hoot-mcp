"""Validation of Graph metadata returned OUTSIDE the untrusted envelope.

Ids, timestamps and similar fields are emitted as top-level metadata (CC-tool-registry,
ADR-20261026-untrusted-content). Graph is trusted for transport but its payloads may
echo attacker-influenced data, so anything placed outside the ``content`` Envelope
must have a strict, known shape:

- ids: same charset/length as :func:`hoot.graph.validate_id` (unencoded);
- datetimes: parsed and re-emitted in a normalised ISO 8601 form.

Shared by the mail and calendar tools.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Final

from hoot.graph import GraphError
from hoot.graph.validation import MAX_ID_LENGTH

_ID_RE: Final = re.compile(r"[A-Za-z0-9=_\-+/]+")
_MAX_DATETIME_LEN: Final = 64


def is_valid_id(value: Any) -> bool:
    """True if ``value`` is a Graph id with the charset/length ``validate_id`` accepts."""
    return (
        isinstance(value, str)
        and 0 < len(value) <= MAX_ID_LENGTH
        and _ID_RE.fullmatch(value) is not None
    )


def meta_id(value: Any) -> str:
    """Return a required id or raise ``GraphError("graph_error")`` (fixed message)."""
    if not is_valid_id(value):
        raise GraphError("graph_error")
    result: str = value
    return result


def optional_id(value: Any) -> str | None:
    """Return an optional id, or ``None`` when absent or malformed (dropped, never echoed)."""
    return value if is_valid_id(value) else None


def parse_datetime(value: Any) -> datetime | None:
    """Parse a Graph ISO 8601 timestamp (``Z``/offset/naive; >6 fraction digits ok).

    Returns ``None`` when absent or malformed.
    """
    if not isinstance(value, str) or not 0 < len(value) <= _MAX_DATETIME_LEN:
        return None
    if not value.isascii():
        return None
    text = value.strip()
    # Graph emits up to 7 fractional digits; fromisoformat accepts any count but be explicit.
    match = re.fullmatch(r"(.*T\d\d:\d\d:\d\d)\.(\d+)(.*)", text)
    if match is not None:
        text = f"{match.group(1)}.{match.group(2)[:6].ljust(6, '0')}{match.group(3)}"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def format_datetime(value: datetime) -> str:
    """Aware -> UTC ``...Z`` (full precision); naive -> naive ISO (wall clock)."""
    if value.tzinfo is not None and value.utcoffset() is not None:
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return value.isoformat()


def meta_datetime(value: Any) -> str | None:
    """Parse and re-emit a timestamp in normalised ISO form; ``None`` if malformed."""
    parsed = parse_datetime(value)
    return None if parsed is None else format_datetime(parsed)
