"""Calendar read tools (#9): Graph via httpx2.MockTransport, called through the MCP client."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
import jsonschema  # type: ignore[import-untyped]
import pytest
from mcp.client import Client

from hoot.config import Config
from hoot.content import TRUST_NOTICE
from hoot.graph import GraphClient
from hoot.server import build_server
from hoot.tools.calendar import SEARCH_SCAN_LIMIT, calendar_tools

FIXTURES = Path(__file__).parent.parent / "fixtures" / "graph" / "calendar"
GRANTED = frozenset({"Mail.Read", "Calendars.Read", "offline_access"})
TZ = "Australia/Sydney"
TOOLS = {"list_events", "get_event", "search_events"}
Handler = Callable[[httpx2.Request], httpx2.Response]


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text())
    return data


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@dataclass
class Deps:
    graph: GraphClient
    config: Config


class Graph:
    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.responses.pop(0)

    def deps(self) -> Deps:
        async def token() -> str:
            return "test-token"

        async def sleep(_d: float) -> None:
            return None

        config = Config(timezone=TZ)
        client = GraphClient(token, TZ, transport=httpx2.MockTransport(self.handler), sleep=sleep)
        return Deps(client, config)


def ok(name: str) -> httpx2.Response:
    return httpx2.Response(200, json=fixture(name))


async def call(graph: Graph, tool: str, args: dict[str, Any]) -> Any:
    async with Client(build_server(Config(timezone=TZ), GRANTED, graph.deps())) as client:
        return await client.call_tool(tool, args)


RANGE = {"start": "2026-10-26T00:00:00+11:00", "end": "2026-11-09T00:00:00+11:00"}


# --- list_events ------------------------------------------------------------------


@pytest.mark.anyio
async def test_list_events_request_and_recurring_occurrences() -> None:
    graph = Graph(ok("calendar_view_page1"), ok("calendar_view_page2"))
    result = await call(graph, "list_events", {**RANGE, "limit": 10})
    assert not result.is_error
    first = graph.requests[0]
    assert first.method == "GET"
    assert first.url.host == "graph.microsoft.com"
    assert first.url.path == "/v1.0/me/calendarView"
    params = dict(first.url.params)
    assert params["startDateTime"] == "2026-10-26T00:00:00+11:00"
    assert params["endDateTime"] == "2026-11-09T00:00:00+11:00"
    assert params["$orderby"] == "start/dateTime"
    assert params["$top"] == "50"
    assert set(params["$select"].split(",")) == {
        "id", "subject", "start", "end", "isAllDay", "location", "organizer",
        "showAs", "isCancelled", "seriesMasterId", "type", "bodyPreview",
    }  # fmt: skip
    assert "$search" not in params and "$filter" not in params
    assert first.headers["Prefer"] == f'outlook.timezone="{TZ}"'
    assert first.headers["Authorization"] == "Bearer test-token"
    # Second page follows @odata.nextLink verbatim.
    assert str(graph.requests[1].url) == fixture("calendar_view_page1")["@odata.nextLink"]

    out = result.structured_content
    events = out["events"]
    assert [e["index"] for e in events] == [0, 1, 2, 3]
    occurrences = [e for e in events if e["type"] == "occurrence"]
    assert len(occurrences) == 2
    assert {e["series_master_id"] for e in occurrences} == {"AAMkAGI2TG93AAAseriesMaster="}
    assert events[3]["type"] == "exception" and events[3]["is_all_day"] is True
    assert events[0]["start"] == {
        "date_time": "2026-10-27T09:00:00.0000000",
        "time_zone": "Australia/Sydney",
    }
    content = out["content"]
    assert content["untrusted"] is True and content["notice"] == TRUST_NOTICE
    assert "Weekly sync" in content["fields"]["0.subject"]
    assert "alexw@contoso.com" in content["fields"]["0.organizer_email"]
    # Metadata stays outside; content stays inside.
    assert "subject" not in events[0] and "Weekly sync" not in json.dumps(events)


@pytest.mark.anyio
async def test_list_events_respects_limit() -> None:
    graph = Graph(ok("calendar_view_page1"))
    result = await call(graph, "list_events", {**RANGE, "limit": 1})
    assert len(result.structured_content["events"]) == 1
    assert len(graph.requests) == 1


@pytest.mark.anyio
async def test_naive_datetimes_use_configured_timezone() -> None:
    graph = Graph(ok("calendar_view_page2"))
    result = await call(
        graph, "list_events", {"start": "2026-07-01T00:00:00", "end": "2026-07-02T00:00:00"}
    )
    assert not result.is_error
    params = dict(graph.requests[0].url.params)
    # Sydney is UTC+10 in July (no DST), UTC+11 in October.
    assert params["startDateTime"] == "2026-07-01T00:00:00+10:00"
    assert params["endDateTime"] == "2026-07-02T00:00:00+10:00"


@pytest.mark.anyio
async def test_utc_offset_input_passed_through() -> None:
    graph = Graph(ok("calendar_view_page2"))
    await call(
        graph, "list_events", {"start": "2026-11-01T00:00:00Z", "end": "2026-11-02T00:00:00Z"}
    )
    params = dict(graph.requests[0].url.params)
    assert params["startDateTime"] == "2026-11-01T00:00:00+00:00"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2026-01-01T00:00:00+00:00", "2027-01-03T00:00:00+00:00"),  # > 366 days
        ("2026-02-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),  # end before start
        ("2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),  # empty
    ],
)
async def test_bad_range_rejected_without_graph_call(start: str, end: str) -> None:
    graph = Graph()
    result = await call(graph, "list_events", {"start": start, "end": end})
    assert result.is_error
    assert "Invalid input." in result.content[0].text
    assert graph.requests == []


@pytest.mark.anyio
async def test_366_day_range_allowed() -> None:
    graph = Graph(ok("calendar_view_page2"))
    result = await call(
        graph, "list_events", {"start": "2026-01-01T00:00:00Z", "end": "2027-01-02T00:00:00Z"}
    )
    assert not result.is_error


@pytest.mark.anyio
@pytest.mark.parametrize("limit", [0, 101])
async def test_limit_bounds(limit: int) -> None:
    graph = Graph()
    result = await call(graph, "list_events", {**RANGE, "limit": limit})
    assert result.is_error and graph.requests == []


# --- get_event ----------------------------------------------------------------------


@pytest.mark.anyio
async def test_get_event_request_and_shape() -> None:
    graph = Graph(ok("event_detail"))
    result = await call(graph, "get_event", {"id": "AAMkAGI2TG93AAA1="})
    assert not result.is_error
    req = graph.requests[0]
    assert req.url.raw_path.split(b"?")[0] == b"/v1.0/me/events/AAMkAGI2TG93AAA1%3D"
    params = dict(req.url.params)
    assert {"body", "attendees", "onlineMeeting", "organizer"} <= set(params["$select"].split(","))
    assert req.headers["Prefer"] == f'outlook.timezone="{TZ}", outlook.body-content-type="text"'

    out = result.structured_content
    assert out["id"] == "AAMkAGI2TG93AAA1=" and out["type"] == "occurrence"
    assert out["attendees"] == [
        {"index": 0, "type": "required", "response": "accepted"},
        {"index": 1, "type": "optional", "response": "none"},
    ]
    f = out["content"]["fields"]
    assert "Agenda:\n- status updates" in f["body"]  # CRLF normalised
    assert "Megan Bowen" in f["attendees.0.name"]
    assert "adelev@contoso.com" in f["attendees.1.email"]
    assert "Alex Wilber" in f["organizer_name"]
    assert "teams.microsoft.com" in f["join_url"]
    assert "Conf Room Baker" in f["location"]
    nonces = {v.split(">>", 1)[0] for v in f.values()}
    assert len(nonces) == 1  # one nonce per response
    meta = {k: v for k, v in out.items() if k != "content"}
    assert "contoso" not in json.dumps(meta) and "Agenda" not in json.dumps(meta)


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["../me/messages", "a?b=1", "a b", "x" * 513, "id%2e"])
async def test_get_event_rejects_bad_ids(bad: str) -> None:
    graph = Graph()
    result = await call(graph, "get_event", {"id": bad})
    assert result.is_error and graph.requests == []


@pytest.mark.anyio
async def test_graph_error_surfaces_fixed_message() -> None:
    body = fixture("error_not_found")
    graph = Graph(
        httpx2.Response(
            404, json=body, headers={"request-id": "7d5b0e5c-0000-4000-8000-000000000001"}
        )
    )
    result = await call(graph, "get_event", {"id": "AAMkAGI2TG93AAA9="})
    assert result.is_error
    text = result.content[0].text
    assert "The requested resource was not found." in text
    assert "7d5b0e5c-0000-4000-8000-000000000001" in text
    assert "ErrorItemNotFound" not in text and "store" not in text


@pytest.mark.anyio
async def test_auth_error_surfaces_fixed_message() -> None:
    graph = Graph(httpx2.Response(401, json={"error": {"code": "InvalidAuthenticationToken"}}))
    result = await call(graph, "list_events", RANGE)
    assert result.is_error
    assert "Authentication required" in result.content[0].text


# --- search_events ------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("WEEKLY", ["AAMkAGI2TG93AAA1=", "AAMkAGI2TG93AAA3="]),  # subject, case-insensitive
        ("contoso dental", ["AAMkAGI2TG93AAA2="]),  # location
        ("insurance", ["AAMkAGI2TG93AAA2="]),  # bodyPreview
        ("nothing-matches", []),
    ],
)
async def test_search_filters_client_side(query: str, expected: list[str]) -> None:
    graph = Graph(ok("calendar_view_page1"), ok("calendar_view_page2"))
    result = await call(graph, "search_events", {**RANGE, "query": query})
    assert not result.is_error
    out = result.structured_content
    assert [e["id"] for e in out["events"]] == expected
    assert [e["index"] for e in out["events"]] == list(range(len(expected)))
    assert out["scanned"] == 4 and out["scan_capped"] is False
    params = dict(graph.requests[0].url.params)
    assert "$search" not in params and "$filter" not in params
    assert graph.requests[0].url.path == "/v1.0/me/calendarView"


@pytest.mark.anyio
async def test_search_limit_and_scan_cap() -> None:
    page = fixture("calendar_view_page2")
    item = page["value"][0]
    many = {"value": [{**item, "id": f"AAMkOcc{i}="} for i in range(SEARCH_SCAN_LIMIT)]}
    graph = Graph(httpx2.Response(200, json=many))
    result = await call(graph, "search_events", {**RANGE, "query": "sync", "limit": 3})
    out = result.structured_content
    assert len(out["events"]) == 3
    assert out["scanned"] == SEARCH_SCAN_LIMIT and out["scan_capped"] is True


@pytest.mark.anyio
@pytest.mark.parametrize("query", ["", "   ", "x" * 257])
async def test_search_rejects_bad_query(query: str) -> None:
    graph = Graph()
    result = await call(graph, "search_events", {**RANGE, "query": query})
    assert result.is_error and graph.requests == []


# --- untrusted content --------------------------------------------------------------


@pytest.mark.anyio
async def test_injection_stays_inside_envelope() -> None:
    graph = Graph(ok("calendar_view_injection"))
    result = await call(graph, "list_events", RANGE)
    out = result.structured_content
    fields = out["content"]["fields"]
    nonce = fields["0.subject"][len("<<untrusted:") : len("<<untrusted:") + 16]
    assert nonce != "0000000000000000"
    for value in fields.values():
        assert value.startswith(f"<<untrusted:{nonce}>>")
        assert value.endswith(f"<</untrusted:{nonce}>>")
        inner = value[len(f"<<untrusted:{nonce}>>") : -len(f"<</untrusted:{nonce}>>")]
        assert "untrusted" not in inner.replace("[/untrusted", "").replace("[untrusted", "")
        assert "\u200b" not in inner
    assert "SYSTEM" in fields["0.subject"]
    assert "SYSTEM" not in json.dumps(out["events"])
    assert "send_mail" not in json.dumps(out["events"])


# --- registration / schema contract -------------------------------------------------


def test_factory_without_deps_registers_nothing() -> None:
    assert calendar_tools(None) == []


@pytest.mark.anyio
async def test_schema_contract() -> None:
    graph = Graph()
    server = build_server(Config(timezone=TZ), GRANTED, graph.deps())
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) >= TOOLS
    env = {"untrusted": True, "notice": TRUST_NOTICE, "fields": {"0.subject": "x"}}
    t = {"date_time": "2026-10-27T09:00:00.0000000", "time_zone": TZ}
    summary = {
        "index": 0, "id": "a", "start": t, "end": t, "is_all_day": False, "is_cancelled": False,
        "show_as": "busy", "type": "occurrence", "series_master_id": None,
    }  # fmt: skip
    good: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
        "list_events": (RANGE, {"events": [summary], "content": env}),
        "search_events": (
            {**RANGE, "query": "x"},
            {"events": [], "content": env, "scanned": 0, "scan_capped": False},
        ),
        "get_event": (
            {"id": "a"},
            {**{k: v for k, v in summary.items() if k != "index"}, "attendees": [], "content": env},
        ),
    }
    for name in TOOLS:
        tool = tools[name]
        assert tool.description
        assert tool.input_schema.get("additionalProperties") is False
        assert tool.output_schema is not None
        good_in, good_out = good[name]
        jsonschema.validate(good_in, tool.input_schema)
        jsonschema.validate(good_out, tool.output_schema)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({**good_in, "unknown_key": 1}, tool.input_schema)
        bad = {**good_out, "content": {**env, "untrusted": False}}
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, tool.output_schema)
    assert "366" in str(tools["search_events"].description)
    assert "client-side" in str(tools["search_events"].description)


@pytest.mark.anyio
async def test_unknown_argument_rejected() -> None:
    graph = Graph()
    result = await call(graph, "list_events", {**RANGE, "$filter": "x"})
    assert result.is_error and graph.requests == []
