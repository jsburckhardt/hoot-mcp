"""Input validation for Graph resource IDs and search terms."""

from __future__ import annotations

import re
import unicodedata
from typing import Final
from urllib.parse import quote

from hoot.graph.errors import GraphError

MAX_ID_LENGTH: Final = 512
MAX_SEARCH_LENGTH: Final = 256
_ID_RE: Final = re.compile(r"[A-Za-z0-9=_\-+/]+")


def validate_id(value: str) -> str:
    """Validate a Graph resource ID and return it URL-encoded as one path segment."""
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= MAX_ID_LENGTH
        or _ID_RE.fullmatch(value) is None
    ):
        raise GraphError("invalid_input")
    return quote(value, safe="")


def search_term(value: str) -> str:
    """Validate a free-text search term; rejects quotes and control characters."""
    if not isinstance(value, str):
        raise GraphError("invalid_input")
    term = value.strip()
    if not term or len(term) > MAX_SEARCH_LENGTH or '"' in term:
        raise GraphError("invalid_input")
    if any(unicodedata.category(ch).startswith("C") for ch in term):
        raise GraphError("invalid_input")
    return term
