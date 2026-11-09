"""End to end: env config → build_server → MCP client → tools → real GoogleClient →
real write guard → fake Google transport (fixtures). Plus: Microsoft config still
registers the Microsoft tools only (ADR-20261102-google-provider)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from mcp.client import Client

from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_MODIFY, load_config
from hoot.google import GoogleClient
from hoot.google.client import EVENTS_URL, GMAIL_BASE_URL, WriteGuardError
from hoot.graph import GraphClient
from hoot.server import build_server
from hoot.tools.calendar import calendar_tools
from hoot.tools.deps import ToolDeps
from hoot.tools.gcal import gcal_tools
from hoot.tools.gmail import gmail_tools
from hoot.tools.gmail_mark import gmail_mark_tools
from hoot.tools.mail import mail_tools
from hoot.tools.mail_mark import mail_mark_tools

FIX = Path(__file__).parent / "fixtures" / "google"
MSG = "f000000000000001"
EVENT = "fakeevent1"
GOOGLE_ENV = {
    "HOOT_PROVIDER": "google",
    "HOOT_GOOGLE_CLIENT_ID": "123456789012-abcdef0123456789.apps.googleusercontent.com",
    "HOOT_GOOGLE_CLIENT_SECRET": "GOCSPX-FAKEsecretFAKEsecret0123",  # fake
    "HOOT_ALLOW_MAIL_MARK": "true",
    "HOOT_ACCOUNT": "gmail",
    "HOOT_TIMEZONE": "UTC",
}
GRANTED = frozenset({GMAIL_MODIFY, CALENDAR_EVENTS_READONLY})
ARGS: dict[str, dict[str, Any]] = {
    "list_folders": {},
    "list_messages": {"folder": "inbox"},
    "get_message": {"id": MSG},
    "search_messages": {"query": "invoice"},
    "list_events": {"start": "2026-01-01T00:00:00Z", "end": "2026-01-31T00:00:00Z"},
    "get_event": {"id": EVENT},
    "search_events": {
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-01-31T00:00:00Z",
        "query": "standup",
    },
    "mark_read": {"ids": [MSG], "read": True},
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _fixture(*parts: str) -> Any:
    return json.loads((FIX.joinpath(*parts)).read_text(encoding="utf-8"))


def _with_id(data: Any, mid: str) -> Any:
    return {**data, "id": mid}


class FakeGoogle:
    """Routes guarded requests to fixtures; records what reached the network edge."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        assert request.headers["authorization"] == "Bearer FAKE-token"
        url = str(request.url.copy_with(query=None))
        gm = GMAIL_BASE_URL
        if request.method == "POST":
            assert url == f"{gm}/messages/{MSG}/modify"
            return httpx2.Response(200, json={"id": MSG})
        body: Any
        if url == f"{gm}/labels":
            body = _fixture("gmail", "labels.json")
        elif url.startswith(f"{gm}/labels/"):
            body = _fixture("gmail", "label_inbox.json")
        elif url == f"{gm}/messages":
            body = _fixture("gmail", "messages_list.json")
        elif url.startswith(f"{gm}/messages/"):
            mid = url.rsplit("/", 1)[1]
            fmt = request.url.params.get("format")
            name = "message_full.json" if fmt == "full" else "message_metadata.json"
            body = _with_id(_fixture("gmail", name), mid)
        elif url == EVENTS_URL:
            body = _fixture("calendar", "events_page.json")
        elif url == f"{EVENTS_URL}/{EVENT}":
            body = _fixture("calendar", "event_detail.json")
        else:  # pragma: no cover - a new endpoint must get a route here
            raise AssertionError(f"unexpected request {request.method} {url}")
        return httpx2.Response(200, json=body)


async def _token() -> str:
    return "FAKE-token"


@pytest.mark.anyio
async def test_google_server_end_to_end_all_eight_tools() -> None:
    config = load_config(GOOGLE_ENV)
    fake = FakeGoogle()
    google = GoogleClient(token_provider=_token, transport=httpx2.MockTransport(fake))
    deps = ToolDeps(graph=None, config=config, google=google)
    server = build_server(config, GRANTED, deps)
    try:
        async with Client(server) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert names == set(ARGS)
            for name, args in ARGS.items():
                before = len(fake.requests)
                result = await client.call_tool(name, args)
                assert not result.is_error, (name, result.content)
                assert result.structured_content is not None
                assert len(fake.requests) > before, f"{name} sent no request"
    finally:
        await deps.aclose()

    hosts = {r.url.host for r in fake.requests}
    assert hosts <= {"gmail.googleapis.com", "www.googleapis.com"}
    writes = [r for r in fake.requests if r.method != "GET"]
    assert len(writes) == 1
    assert json.loads(writes[0].content) == {"removeLabelIds": ["UNREAD"]}


@pytest.mark.anyio
async def test_google_move_messages_end_to_end() -> None:
    # #60 AC-4: config → server → tool → real GoogleClient (label lookup) → real guard.
    env = {**GOOGLE_ENV, "HOOT_ALLOW_MAIL_MOVE": "true", "HOOT_MAIL_MOVE_FOLDERS": "name 1"}
    config = load_config(env)
    fake = FakeGoogle()
    google = GoogleClient(
        token_provider=_token,
        transport=httpx2.MockTransport(fake),
        move_label_names=config.mail_move_folders,
    )
    deps = ToolDeps(graph=None, config=config, google=google)
    server = build_server(config, GRANTED, deps)
    try:
        async with Client(server) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert {"move_messages", "mark_read"} <= names
            bad = await client.call_tool("move_messages", {"ids": [MSG], "folder": "TRASH"})
            assert bad.is_error and fake.requests == []  # rejected before any request
            result = await client.call_tool("move_messages", {"ids": [MSG], "folder": "Name 1"})
            assert not result.is_error, result.content
            assert result.structured_content == {
                "results": [{"id": MSG, "status": "ok", "error_code": None, "new_id": MSG}],
                "moved": 1,
            }
        # The guard allows only the label the client resolved: a SPAM/other-label body
        # through the same client is blocked before the transport.
        for label in ("SPAM", "TRASH", "Label_2"):
            with pytest.raises(WriteGuardError):
                await google._http.post(  # probing the real guard
                    f"{GMAIL_BASE_URL}/messages/{MSG}/modify",
                    content=b'{"addLabelIds":["'
                    + label.encode()
                    + b'"],"removeLabelIds":["INBOX"]}',
                )
    finally:
        await deps.aclose()
    assert [(r.method, r.url.path.rsplit("/", 1)[-1]) for r in fake.requests] == [
        ("GET", "labels"),
        ("POST", "modify"),
    ]
    assert fake.requests[1].content == b'{"addLabelIds":["Label_1"],"removeLabelIds":["INBOX"]}'


@pytest.mark.anyio
async def test_google_write_guard_blocks_before_transport() -> None:
    fake = FakeGoogle()
    google = GoogleClient(token_provider=_token, transport=httpx2.MockTransport(fake))
    try:
        with pytest.raises(WriteGuardError):
            await google._http.delete(f"{GMAIL_BASE_URL}/messages/{MSG}")
    finally:
        await google.aclose()
    assert fake.requests == []


@pytest.mark.anyio
async def test_microsoft_config_registers_microsoft_tools_only() -> None:
    config = load_config({"HOOT_ALLOW_MAIL_MARK": "true", "HOOT_TIMEZONE": "UTC"})
    assert config.provider == "microsoft"
    seen: list[httpx2.Request] = []

    def edge(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(500)

    graph = GraphClient(_token, "UTC", httpx2.MockTransport(edge))
    deps = ToolDeps(graph=graph, config=config)
    granted = frozenset({"Mail.ReadWrite", "Calendars.Read", "offline_access"})
    server = build_server(config, granted, deps)
    try:
        async with Client(server) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            for name in ("list_folders", "list_events"):
                await client.call_tool(name, ARGS[name])
    finally:
        await deps.aclose()
    assert names == set(ARGS)
    assert seen and {r.url.host for r in seen} == {"graph.microsoft.com"}
    # Same names on both providers, so check the wiring: Google factories need
    # ToolDeps.google and refuse these deps; Microsoft factories accept them.
    for factory in (gmail_tools, gcal_tools, gmail_mark_tools):
        with pytest.raises(TypeError):
            factory(deps)
    for ms_factory in (mail_tools, calendar_tools, mail_mark_tools):
        assert ms_factory(deps)


# --- two configured calendars (#55) ------------------------------------------------

FAMILY = "fakefamily0000000001@group.calendar.google.com"
FAMILY_EVENTS = (
    "https://www.googleapis.com/calendar/v3/calendars/"
    "fakefamily0000000001%40group.calendar.google.com/events"
)
SECONDARY_EVENT = "FAKEId00000001"


class TwoCalendars:
    """Primary + family fixtures, matched on the raw (encoded) path at the network edge."""

    def __init__(self) -> None:
        self.paths: list[bytes] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET"
        raw = request.url.raw_path.split(b"?", 1)[0]
        self.paths.append(raw)
        prefix = b"/calendar/v3/calendars/"
        if raw == prefix + b"primary/events":
            return httpx2.Response(200, json=_fixture("calendar", "events_page.json"))
        if raw == FAMILY_EVENTS.removeprefix("https://www.googleapis.com").encode():
            return httpx2.Response(200, json=_fixture("calendar", "events_page_secondary.json"))
        if raw.endswith(b"/events/" + SECONDARY_EVENT.encode()):
            item = _fixture("calendar", "events_page_secondary.json")["items"][0]
            return httpx2.Response(200, json=item)
        raise AssertionError("unexpected request")  # pragma: no cover


@pytest.mark.anyio
async def test_two_calendars_end_to_end_through_client_and_guard() -> None:
    env = {**GOOGLE_ENV, "HOOT_GOOGLE_CALENDARS": f"primary,family={FAMILY}"}
    config = load_config(env)
    fake = TwoCalendars()
    google = GoogleClient(
        token_provider=_token,
        transport=httpx2.MockTransport(fake),
        calendar_ids=[ref.id for ref in config.google_calendars],
    )
    deps = ToolDeps(graph=None, config=config, google=google)
    server = build_server(config, GRANTED, deps)
    rng = {"start": "2026-01-01T00:00:00Z", "end": "2026-03-01T00:00:00Z"}
    try:
        async with Client(server) as client:
            result = await client.call_tool("list_events", {**rng, "limit": 100})
            assert not result.is_error, result.content
            out = result.structured_content
            assert out is not None
            labels = [(e["id"], e["calendar"]) for e in out["events"]]
            assert ("FAKEId00000001", "family") in labels
            assert ("fakeevent1", "primary") in labels
            starts = [e["start"]["date_time"] for e in out["events"]]
            assert starts == sorted(starts)
            assert out["calendar_errors"] == []
            assert out["truncated"] is True  # primary fixture has a nextPageToken

            result = await client.call_tool(
                "search_events", {**rng, "query": "x", "calendar": "family"}
            )
            assert not result.is_error
            assert result.structured_content is not None
            assert {e["calendar"] for e in result.structured_content["events"]} == {"family"}

            result = await client.call_tool(
                "get_event", {"id": SECONDARY_EVENT, "calendar": "family"}
            )
            assert not result.is_error
            assert result.structured_content is not None
            assert result.structured_content["calendar"] == "family"

            before = len(fake.paths)
            result = await client.call_tool("list_events", {**rng, "calendar": "holidays"})
            assert result.is_error
            assert len(fake.paths) == before
        with pytest.raises(WriteGuardError):
            await google._http.get(
                "https://www.googleapis.com/calendar/v3/calendars/other%40example.com/events"
            )
        with pytest.raises(WriteGuardError):
            await google._http.get(FAMILY_EVENTS.replace("%40", "%2540"))
    finally:
        await deps.aclose()
    assert len(fake.paths) == 4  # primary + family, family search, family get
    assert all(b"%40" in p for p in fake.paths if b"fakefamily" in p)
