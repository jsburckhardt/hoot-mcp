"""Strict validation for Gmail / Google Calendar ids and parameters (CC-google-client).

Every id is checked against a narrow charset before it becomes a URL path segment, so
message/label/event paths never need percent-encoding and cannot contain ``/``, ``.``,
``%``, ``?`` or ``#``. Calendar ids (``@ . # _ - +``) are percent-encoded exactly once
by the client and must also be configured (``HOOT_GOOGLE_CALENDARS``).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Final

from hoot.config import CALENDAR_ID_RE
from hoot.graph.errors import GraphError
from hoot.graph.validation import search_term

MESSAGE_ID_RE: Final = re.compile(r"[0-9a-f]{8,32}")
LABEL_ID_RE: Final = re.compile(r"[A-Za-z0-9_]{1,64}")
EVENT_ID_RE: Final = re.compile(r"[A-Za-z0-9_]{1,1024}")
PAGE_TOKEN_RE: Final = re.compile(r"[A-Za-z0-9_\-]{1,512}")


def _match(pattern: re.Pattern[str], value: object) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise GraphError("invalid_input")
    return value


def message_id(value: object) -> str:
    """Gmail message id: ``^[0-9a-f]{8,32}$`` (lowercase hex)."""
    return _match(MESSAGE_ID_RE, value)


def label_id(value: object) -> str:
    """Gmail label id: ``^[A-Za-z0-9_]{1,64}$`` (system ``INBOX`` or ``Label_N``)."""
    return _match(LABEL_ID_RE, value)


def event_id(value: object) -> str:
    """Calendar event id: ``^[A-Za-z0-9_]{1,1024}$`` (base32hex + instance suffix)."""
    return _match(EVENT_ID_RE, value)


def calendar_id(value: object) -> str:
    """Calendar id: ``CALENDAR_ID_RE`` (letters, digits, ``@ . # _ - +``; no ``/ ? %``)."""
    return _match(CALENDAR_ID_RE, value)


def page_token(value: object) -> str:
    """Opaque Google ``pageToken``: ``^[A-Za-z0-9_-]{1,512}$`` (never a URL)."""
    return _match(PAGE_TOKEN_RE, value)


def gmail_query(value: object) -> str:
    """Gmail ``q`` term: same rules as Graph ``search_term`` (no quotes/backslash/control)."""
    if not isinstance(value, str):
        raise GraphError("invalid_input")
    return search_term(value)


def _aware(dt: object) -> datetime:
    if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
        raise GraphError("invalid_input")
    return dt


def rfc3339(dt: object) -> str:
    """Timezone-aware datetime → RFC 3339 with offset, seconds precision."""
    return _aware(dt).isoformat(timespec="seconds")


def before_epoch(dt: object) -> int:
    """Timezone-aware datetime → Unix seconds for Gmail's ``before:`` operator."""
    value = int(_aware(dt).timestamp())
    if value < 0:
        raise GraphError("invalid_input")
    return value
