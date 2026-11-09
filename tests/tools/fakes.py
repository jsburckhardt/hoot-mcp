"""Test-only tool specs proving capability gating and the schema contract."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from types import MappingProxyType
from typing import Any, Literal

import httpx2
import pytest
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from hoot.config import (
    CAP_CALENDAR_READ,
    CAP_CALENDAR_WRITE,
    CAP_MAIL_MARK,
    CAP_MAIL_MOVE,
    CAP_MAIL_READ,
    PROVIDER_GOOGLE,
    PROVIDER_MICROSOFT,
    Config,
)
from hoot.content import TRUST_NOTICE, Envelope, envelope, new_nonce
from hoot.google import GoogleClient
from hoot.graph import GraphClient, GraphError
from hoot.tools import CAPABILITIES, Capability, Kind, ToolSpec, registry
from hoot.tools.deps import ToolDeps

ALL_CAPS = frozenset(
    {CAP_MAIL_READ, CAP_CALENDAR_READ, CAP_CALENDAR_WRITE, CAP_MAIL_MARK, CAP_MAIL_MOVE}
)


def fake_deps(config: Config | None = None) -> ToolDeps:
    """ToolDeps whose Graph client never reaches the network (every call -> HTTP 500)."""

    async def token() -> str:
        return "test-token"

    graph = GraphClient(token, "UTC", httpx2.MockTransport(lambda r: httpx2.Response(500)))
    return ToolDeps(graph=graph, config=config or Config())


class EchoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=100)
    limit: int = 10


class EchoOut(BaseModel):
    content: Envelope


async def _echo(inp: EchoIn) -> EchoOut:
    return EchoOut(content=envelope({"subject": inp.text}, {}, new_nonce()))


class CreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str


class CreateOut(BaseModel):
    id: str


async def _create(inp: CreateIn) -> CreateOut:
    return CreateOut(id="fake-1")


FAKE_READ = ToolSpec(
    "fake_read", "Fake read tool.", EchoIn, EchoOut, _echo, CAP_MAIL_READ, Kind.READ, content=True
)
FAKE_WRITE = ToolSpec(
    "fake_create_event",
    "Fake calendar.write tool.",
    CreateIn,
    CreateOut,
    _create,
    CAP_CALENDAR_WRITE,
    Kind.WRITE,
    annotations=ToolAnnotations(read_only_hint=False),
)


def install(
    monkeypatch: pytest.MonkeyPatch,
    reads: Sequence[ToolSpec[Any, Any]] = (FAKE_READ,),
    writes: Sequence[ToolSpec[Any, Any]] = (FAKE_WRITE,),
    enabled: frozenset[str] | None = ALL_CAPS,
) -> None:
    """Monkeypatch the module-level capability table (and optionally enabled set)."""
    table: dict[str, Capability] = dict(CAPABILITIES)

    def both(*factories: Any) -> MappingProxyType[str, Sequence[Any]]:
        return MappingProxyType({PROVIDER_MICROSOFT: factories, PROVIDER_GOOGLE: factories})

    table[CAP_MAIL_READ] = replace(table[CAP_MAIL_READ], factories=both(lambda _d: list(reads)))
    table[CAP_CALENDAR_READ] = replace(table[CAP_CALENDAR_READ], factories=both())
    table[CAP_CALENDAR_WRITE] = replace(
        table[CAP_CALENDAR_WRITE], factories=both(lambda _d: list(writes))
    )
    monkeypatch.setattr(registry, "CAPABILITIES", MappingProxyType(table))
    if enabled is not None:
        monkeypatch.setattr(registry, "enabled_capabilities", lambda _c: enabled)


# Valid tool inputs/outputs per tool name (schema contract fixtures).
FIXTURES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "fake_read": (
        {"text": "hi"},
        {"content": {"untrusted": True, "notice": TRUST_NOTICE, "fields": {"subject": "x"}}},
    ),
    "fake_create_event": ({"subject": "x"}, {"id": "a"}),
}


# --- Google (frozen GoogleClient interface, CC-google-client) --------------------

GOOGLE_CONFIG = Config(provider=PROVIDER_GOOGLE, account="gmail")


class FakeGoogleClient(GoogleClient):
    """In-memory stand-in for ``hoot.google.GoogleClient`` (no network, no token).

    ``messages`` holds ``format=full`` messages by id; metadata is derived from them.
    ``errors`` maps a method name (or ``"<method>:<id>"``) to the ``GraphError`` code to raise.
    Every call is recorded in ``calls`` as ``(method, kwargs)``.
    """

    def __init__(
        self,
        *,
        labels: list[dict[str, Any]] | None = None,
        label_details: dict[str, dict[str, Any]] | None = None,
        messages: dict[str, dict[str, Any]] | None = None,
        list_ids: list[str] | None = None,
        next_token: str | None = None,
        events: list[dict[str, Any]] | None = None,
        events_truncated: bool = False,
        calendars: dict[str, tuple[list[dict[str, Any]], bool]] | None = None,
        errors: dict[str, Any] | None = None,
    ) -> None:
        self.labels = labels or []
        self.label_details = label_details or {}
        self.messages = messages or {}
        self.list_ids = list(self.messages) if list_ids is None else list_ids
        self.next_token = next_token
        self.events = events or []
        self.events_truncated = events_truncated
        # Per-calendar ``(events, truncated)``; ``events`` above is the ``primary`` default.
        self.calendars = calendars or {}
        self.errors: dict[str, Any] = errors or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def _hit(self, name: str, key: str | None = None, **kwargs: Any) -> None:
        self.calls.append((name, kwargs))
        for k in (name, f"{name}:{key}"):
            if k in self.errors:
                raise GraphError(self.errors[k])

    async def list_labels(self) -> list[dict[str, Any]]:
        self._hit("list_labels")
        return [dict(lb) for lb in self.labels]

    async def get_label(self, label_id: str) -> dict[str, Any]:
        self._hit("get_label", label_id, label_id=label_id)
        return dict(self.label_details.get(label_id, {"id": label_id}))

    async def get_labels(
        self, label_ids: Sequence[str], concurrency: int = 4
    ) -> list[dict[str, Any] | GraphError]:
        self._hit("get_labels", label_ids=list(label_ids), concurrency=concurrency)
        out: list[dict[str, Any] | GraphError] = []
        for lid in label_ids:
            self.calls.append(("get_label", {"label_id": lid}))
            code = self.errors.get(f"get_label:{lid}")
            if code is not None:
                out.append(GraphError(code))
            else:
                out.append(dict(self.label_details.get(lid, {"id": lid})))
        return out

    async def get_profile(self) -> dict[str, Any]:
        self._hit("get_profile")
        return {"emailAddress": "user1@example.com"}

    async def list_message_ids(
        self,
        *,
        label_ids: tuple[str, ...],
        q: str | None,
        max_results: int,
        page_token: str | None,
        include_spam_trash: bool,
    ) -> tuple[list[str], str | None]:
        self._hit(
            "list_message_ids",
            label_ids=label_ids,
            q=q,
            max_results=max_results,
            page_token=page_token,
            include_spam_trash=include_spam_trash,
        )
        return self.list_ids[:max_results], self.next_token

    async def get_message(
        self, message_id: str, *, fmt: Literal["metadata", "full"]
    ) -> dict[str, Any]:
        self._hit("get_message", message_id, message_id=message_id, fmt=fmt)
        if message_id not in self.messages:
            raise GraphError("not_found")
        return self.messages[message_id]

    async def get_messages_metadata(
        self, ids: Sequence[str], concurrency: int = 4
    ) -> list[dict[str, Any] | GraphError]:
        self._hit("get_messages_metadata", ids=list(ids), concurrency=concurrency)
        out: list[dict[str, Any] | GraphError] = []
        for i in ids:
            code = self.errors.get(f"metadata:{i}")
            if code is not None:
                out.append(GraphError(code))
            elif i not in self.messages:
                out.append(GraphError("not_found"))
            else:
                out.append(self.messages[i])
        return out

    async def list_events(
        self,
        *,
        time_min: datetime,
        time_max: datetime,
        time_zone: str,
        q: str | None,
        max_results: int,
        max_pages: int,
        calendar_id: str = "primary",
    ) -> tuple[list[dict[str, Any]], bool]:
        self._hit(
            "list_events",
            calendar_id,
            time_min=time_min,
            time_max=time_max,
            time_zone=time_zone,
            q=q,
            max_results=max_results,
            max_pages=max_pages,
            calendar_id=calendar_id,
        )
        events, truncated = self.calendars.get(calendar_id, (self.events, self.events_truncated))
        return [dict(e) for e in events], truncated

    async def list_events_many(
        self,
        calendar_ids: Sequence[str],
        *,
        time_min: datetime,
        time_max: datetime,
        time_zone: str,
        q: str | None,
        max_results: int,
        max_pages: int,
        concurrency: int = 4,
    ) -> list[tuple[list[dict[str, Any]], bool] | GraphError]:
        out: list[tuple[list[dict[str, Any]], bool] | GraphError] = []
        for cid in calendar_ids:
            try:
                out.append(
                    await self.list_events(
                        time_min=time_min,
                        time_max=time_max,
                        time_zone=time_zone,
                        q=q,
                        max_results=max_results,
                        max_pages=max_pages,
                        calendar_id=cid,
                    )
                )
            except GraphError as exc:
                out.append(exc)
        return out

    async def get_event(
        self, event_id: str, *, time_zone: str, calendar_id: str = "primary"
    ) -> dict[str, Any]:
        self._hit(
            "get_event", event_id, event_id=event_id, time_zone=time_zone, calendar_id=calendar_id
        )
        events = self.calendars.get(calendar_id, (self.events, False))[0]
        for e in events:
            if e.get("id") == event_id:
                return dict(e)
        raise GraphError("not_found")

    async def set_message_unread(self, message_id: str, unread: bool) -> None:
        self._hit("set_message_unread", message_id, message_id=message_id, unread=unread)

    async def resolve_move_label(self, name: str) -> str:
        self._hit("resolve_move_label", name, label_name=name)
        return "Label_" + name.replace(" ", "_")

    async def move_message(self, message_id: str, label_id: str) -> None:
        self._hit("move_message", message_id, message_id=message_id, label_id=label_id)

    async def aclose(self) -> None:
        self.closed = True


def google_deps(client: FakeGoogleClient | None = None, config: Config = GOOGLE_CONFIG) -> ToolDeps:
    """ToolDeps for a Google server backed by ``FakeGoogleClient``."""
    return ToolDeps(graph=None, config=config, google=client or FakeGoogleClient())
