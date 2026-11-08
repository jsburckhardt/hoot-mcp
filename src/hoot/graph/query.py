"""Typed OData query options. Raw ``$filter``/``$search`` strings are never accepted."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from typing import Any, Final

from hoot.config import MAIL_FOLDER_NAME_RE
from hoot.graph.errors import GraphError
from hoot.graph.validation import search_term, validate_range

MAX_TOP: Final = 100
MAX_SELECT: Final = 32
_FIELD_RE: Final = re.compile(r"[A-Za-z0-9_/]{1,64}")
_SELECT_RE: Final = re.compile(r"[A-Za-z0-9_,/]{1,1024}")
_ORDERBY_RE: Final = re.compile(r"[A-Za-z0-9_/]{1,64}(?: (?:asc|desc))?")


def utc_iso(value: datetime) -> str:
    """Full-precision UTC ISO 8601 with a ``Z`` suffix (aware datetimes only)."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class Query:
    """Validated query options, rendered into Graph params by the client.

    ``search`` is a plain term (see :func:`search_term`); quotes are added here.
    ``start``/``end`` become ``startDateTime``/``endDateTime`` (calendarView).
    ``is_read`` becomes ``$filter=isRead eq true|false`` (folder listing).
    ``received_before`` (tz-aware) becomes ``receivedDateTime lt <UTC>``;
    ``received_on_or_before`` becomes ``receivedDateTime le <UTC>`` (mutually
    exclusive). Timestamps are rendered at full precision (``isoformat``, ``Z``;
    microseconds kept when present). The receivedDateTime clause is rendered first
    in ``$filter`` (Graph requires ``$orderby`` properties to lead ``$filter``).
    ``display_name`` (folder lookup, ADR-20261107-mail-move) must match
    ``MAIL_FOLDER_NAME_RE`` and becomes ``$filter=displayName eq '<name>'`` with single
    quotes doubled (OData string literal); it cannot be combined with other filters.
    ``search`` cannot be combined with ``orderby`` or any filter
    (Graph rejects ``$search`` with ``$filter``/``$orderby`` on messages).
    """

    top: int | None = None
    select: tuple[str, ...] = ()
    orderby: str | None = None
    search: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    is_read: bool | None = None
    received_before: datetime | None = None
    received_on_or_before: datetime | None = None
    display_name: str | None = None

    def __post_init__(self) -> None:
        if self.top is not None and (
            isinstance(self.top, bool)
            or not isinstance(self.top, int)
            or not 1 <= self.top <= MAX_TOP
        ):
            raise GraphError("invalid_input")
        if not isinstance(self.select, tuple) or len(self.select) > MAX_SELECT:
            raise GraphError("invalid_input")
        for name in self.select:
            if not isinstance(name, str) or _FIELD_RE.fullmatch(name) is None:
                raise GraphError("invalid_input")
        if self.select and _SELECT_RE.fullmatch(",".join(self.select)) is None:
            raise GraphError("invalid_input")
        if self.orderby is not None and (
            not isinstance(self.orderby, str) or _ORDERBY_RE.fullmatch(self.orderby) is None
        ):
            raise GraphError("invalid_input")
        if self.search is not None:
            object.__setattr__(self, "search", search_term(self.search))
        if (self.start is None) != (self.end is None):
            raise GraphError("invalid_input")
        if self.start is not None and self.end is not None:
            validate_range(self.start, self.end)
        if self.is_read is not None and not isinstance(self.is_read, bool):
            raise GraphError("invalid_input")
        for bound in (self.received_before, self.received_on_or_before):
            if bound is not None and (
                not isinstance(bound, datetime) or bound.tzinfo is None or bound.utcoffset() is None
            ):
                raise GraphError("invalid_input")
        if self.received_before is not None and self.received_on_or_before is not None:
            raise GraphError("invalid_input")
        if self.display_name is not None and (
            not isinstance(self.display_name, str)
            or MAIL_FOLDER_NAME_RE.fullmatch(self.display_name) is None
            or self.search is not None
            or self.is_read is not None
            or self.received_before is not None
            or self.received_on_or_before is not None
        ):
            raise GraphError("invalid_input")
        if self.search is not None and (
            self.orderby is not None
            or self.is_read is not None
            or self.received_before is not None
            or self.received_on_or_before is not None
        ):
            raise GraphError("invalid_input")

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Query:
        """Build from a mapping; unknown keys (e.g. ``$filter``) are rejected."""
        allowed = {f.name for f in fields(cls)}
        if not isinstance(data, Mapping) or not set(data) <= allowed:
            raise GraphError("invalid_input")
        try:
            return cls(**data)
        except TypeError:
            raise GraphError("invalid_input") from None

    def to_params(self) -> dict[str, str]:
        params: dict[str, str] = {}
        if self.top is not None:
            params["$top"] = str(self.top)
        if self.select:
            params["$select"] = ",".join(self.select)
        if self.orderby is not None:
            params["$orderby"] = self.orderby
        if self.search is not None:
            params["$search"] = f'"{self.search}"'
        if self.start is not None and self.end is not None:
            params["startDateTime"] = self.start.isoformat()
            params["endDateTime"] = self.end.isoformat()
        clauses: list[str] = []
        if self.received_before is not None:
            clauses.append(f"receivedDateTime lt {utc_iso(self.received_before)}")
        if self.received_on_or_before is not None:
            clauses.append(f"receivedDateTime le {utc_iso(self.received_on_or_before)}")
        if self.is_read is not None:
            clauses.append(f"isRead eq {'true' if self.is_read else 'false'}")
        if self.display_name is not None:
            literal = self.display_name.replace("'", "''")  # OData string-literal escape
            clauses.append(f"displayName eq '{literal}'")
        if clauses:
            params["$filter"] = " and ".join(clauses)
        return params
