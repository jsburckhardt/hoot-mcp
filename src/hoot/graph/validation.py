"""Input validation for Graph resource IDs and search terms."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta
from typing import Final
from urllib.parse import quote

from hoot.graph.errors import GraphError

MAX_ID_LENGTH: Final = 512
MAX_SEARCH_LENGTH: Final = 256
MAX_RANGE: Final = timedelta(days=366)
_ID_RE: Final = re.compile(r"[A-Za-z0-9=_\-+/]+")
_WRITE_ID_RE: Final = re.compile(r"[A-Za-z0-9_\-=+]+")


def validate_id(value: str) -> str:
    """Validate a Graph resource ID and return it URL-encoded as one path segment."""
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= MAX_ID_LENGTH
        or _ID_RE.fullmatch(value) is None
    ):
        raise GraphError("invalid_input")
    return quote(value, safe="")


def validate_write_id(value: str) -> str:
    """Strict id check for the write path: ``[A-Za-z0-9_-=+]`` only (no ``/``).

    Returns the id as a path segment that needs no percent-encoding (``=``/``+``
    are valid path characters), so the result never contains ``%``.
    """
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= MAX_ID_LENGTH
        or _WRITE_ID_RE.fullmatch(value) is None
    ):
        raise GraphError("invalid_input")
    segment = quote(value, safe="=+")
    if segment != value or "%" in segment:
        raise GraphError("invalid_input")
    return segment


def search_term(value: str) -> str:
    """Validate a free-text ``$search`` term (NFC-normalised).

    Rejects quotes, backslashes and control/format characters. KQL syntax inside
    the term (e.g. ``from:alice``, ``AND``) is intentionally allowed: the term is
    always wrapped in double quotes by :class:`Query` and cannot escape them.
    """
    if not isinstance(value, str):
        raise GraphError("invalid_input")
    term = unicodedata.normalize("NFC", value).strip()
    if not term or len(term) > MAX_SEARCH_LENGTH or '"' in term or "\\" in term:
        raise GraphError("invalid_input")
    if any(unicodedata.category(ch).startswith("C") for ch in term):
        raise GraphError("invalid_input")
    return term


def validate_range(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Require tz-aware datetimes with ``start < end`` spanning at most 366 days."""
    for dt in (start, end):
        if not isinstance(dt, datetime) or dt.tzinfo is None or dt.utcoffset() is None:
            raise GraphError("invalid_input")
    if not start < end or end - start > MAX_RANGE:
        raise GraphError("invalid_input")
    return start, end
