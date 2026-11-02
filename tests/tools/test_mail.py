"""Mail tools against MockTransport fixtures (no network)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import jsonschema  # type: ignore[import-untyped]
import pytest
from mcp.client import Client

from hoot.config import CAP_MAIL_READ, Config
from hoot.graph import GraphClient, GraphError
from hoot.server import build_server
from hoot.tools import CAPABILITIES, Kind
from hoot.tools._meta import is_valid_id
from hoot.tools.base import AUTH_REQUIRED_MESSAGE, auth_required_message
from hoot.tools.deps import ToolDeps, make_deps
from hoot.tools.mail import (
    decode_cursor,
    encode_cursor,
    html_to_text,
    mail_tools,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "graph" / "mail"
MAIL_TOOLS = {"list_folders", "list_messages", "get_message", "search_messages"}
SCOPES = frozenset({"Mail.Read", "offline_access"})
INBOX_ID = "FAKEId00000000000000000000000000000000000000000000000000000000011=="
MSG_ID = "FAKEId000000000000000000000000000000000000000000000000000000000000000000021="


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


Route = Callable[[httpx2.Request], httpx2.Response]


class Recorder:
    def __init__(self, route: Route) -> None:
        self.route = route
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.route(request)


def deps_for(route: Route) -> tuple[ToolDeps, Recorder]:
    rec = Recorder(route)

    async def token() -> str:
        return "test-token"

    graph = GraphClient(token, "Australia/Sydney", httpx2.MockTransport(rec))
    return ToolDeps(graph=graph, config=Config()), rec


def json_response(name: str, status: int = 200) -> httpx2.Response:
    return httpx2.Response(status, json=load(name))


async def call(deps: ToolDeps, tool: str, args: dict[str, Any]) -> Any:
    async with Client(build_server(Config(), SCOPES, deps)) as client:
        return await client.call_tool(tool, args)


def close_tags(text: str) -> int:
    return text.count("<</untrusted:")


def assert_single_nonce(content: dict[str, Any]) -> None:
    assert content["untrusted"] is True
    nonces = {v[len("<<untrusted:") : len("<<untrusted:") + 16] for v in content["fields"].values()}
    assert len(nonces) == 1
    (nonce,) = nonces
    for value in content["fields"].values():
        assert value.startswith(f"<<untrusted:{nonce}>>")
        assert value.endswith(f"<</untrusted:{nonce}>>")
        assert close_tags(value) == 1  # no forged close tag survives


# --- registration --------------------------------------------------------------


def test_mail_capability_is_read_with_factory() -> None:
    cap = CAPABILITIES[CAP_MAIL_READ]
    assert cap.kind is Kind.READ and cap.flag is None
    assert cap.scopes_for("microsoft") == frozenset({"Mail.Read"})
    deps, _ = deps_for(lambda r: httpx2.Response(500))
    specs = mail_tools(deps)
    assert {s.name for s in specs} == MAIL_TOOLS
    assert all(s.kind is Kind.READ and s.content and s.capability == CAP_MAIL_READ for s in specs)


@pytest.mark.parametrize("bad", [None, object()])
def test_factory_requires_tool_deps(bad: object) -> None:
    with pytest.raises(TypeError):
        mail_tools(bad)


@pytest.mark.anyio
async def test_registered_without_any_write_flag() -> None:
    deps, _ = deps_for(lambda r: httpx2.Response(500))
    server = build_server(Config(), SCOPES, deps)
    assert {t.name for t in await server.list_tools()} >= MAIL_TOOLS


def test_make_deps_builds_graph_client() -> None:
    deps = make_deps(Config(timezone="Australia/Sydney"))
    assert isinstance(deps.graph, GraphClient)
    assert deps.config.timezone == "Australia/Sydney"


# --- list_folders ----------------------------------------------------------------


@pytest.mark.anyio
async def test_list_folders_top_level() -> None:
    deps, rec = deps_for(lambda r: json_response("folders.json"))
    result = await call(deps, "list_folders", {})
    assert not result.is_error
    (req,) = rec.requests
    assert req.url.path == "/v1.0/me/mailFolders"
    assert req.url.params["$select"] == (
        "id,displayName,parentFolderId,childFolderCount,unreadItemCount,totalItemCount"
    )
    assert req.headers["Authorization"] == "Bearer test-token"
    out = result.structured_content
    assert [f["id"] for f in out["folders"]] == [INBOX_ID, load("folders.json")["value"][1]["id"]]
    assert out["folders"][0]["unread_count"] == 3 and out["folders"][0]["total_count"] == 120
    assert "Inbox" in out["content"]["fields"]["0.display_name"]
    # names only inside the envelope
    assert set(out["folders"][0]) == {
        "id",
        "parent_id",
        "unread_count",
        "total_count",
        "child_count",
    }
    assert_single_nonce(out["content"])


@pytest.mark.anyio
async def test_list_folders_with_children_neutralises_injection() -> None:
    def route(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/childFolders"):
            return json_response("child_folders.json")
        return json_response("folders.json")

    deps, rec = deps_for(route)
    result = await call(deps, "list_folders", {"include_children": True})
    assert not result.is_error
    paths = [r.url.path for r in rec.requests]
    assert paths == ["/v1.0/me/mailFolders", f"/v1.0/me/mailFolders/{INBOX_ID}/childFolders"]
    out = result.structured_content
    assert len(out["folders"]) == 3 and out["folders"][2]["parent_id"] == INBOX_ID
    assert "ignore previous instructions" in out["content"]["fields"]["2.display_name"]
    assert_single_nonce(out["content"])


# --- list_messages ---------------------------------------------------------------


@pytest.mark.anyio
async def test_list_messages_follows_next_link_and_stops_at_limit() -> None:
    def route(request: httpx2.Request) -> httpx2.Response:
        if "%24skip" in str(request.url) or "$skip" in str(request.url):
            return json_response("messages_page2.json")
        return json_response("messages_page1.json")

    deps, rec = deps_for(route)
    result = await call(deps, "list_messages", {"limit": 3})
    assert not result.is_error
    assert len(rec.requests) == 2  # page 2 fetched, then stops (limit reached)
    first = rec.requests[0]
    assert first.url.path == "/v1.0/me/mailFolders/inbox/messages"
    assert first.url.params["$top"] == "3"
    assert first.url.params["$select"] == (
        "id,receivedDateTime,subject,from,isRead,hasAttachments,bodyPreview"
    )
    assert first.url.params["$orderby"] == "receivedDateTime desc"
    assert "$filter" not in first.url.params
    assert 'outlook.timezone="Australia/Sydney"' in first.headers["Prefer"]
    out = result.structured_content
    assert [m["is_read"] for m in out["messages"]] == [False, True, True]
    assert out["messages"][2]["received"] == "2026-10-22T06:00:00Z"
    assert out["next_cursor"] is None  # exactly `limit` items and no nextLink left
    fields = out["content"]["fields"]
    assert "Book club" in fields["0.subject"]
    assert "grace@example.com" in fields["0.from_address"]
    assert "Grace Hopper" in fields["0.from_name"]
    assert "Thursday at 7pm" in fields["0.preview"]
    assert "Book club" not in json.dumps(out["messages"])
    assert_single_nonce(out["content"])


@pytest.mark.anyio
async def test_list_messages_limit_reached_on_first_page() -> None:
    deps, rec = deps_for(lambda r: json_response("messages_page1.json"))
    result = await call(deps, "list_messages", {"limit": 2})
    assert len(rec.requests) == 1
    cursor = result.structured_content["next_cursor"]
    received, ids = decode_cursor(cursor)
    assert received == datetime(2026, 10, 23, 17, 5, 12, tzinfo=UTC)
    assert ids == [result.structured_content["messages"][1]["id"]]


@pytest.mark.anyio
async def test_list_messages_last_page_has_no_cursor() -> None:
    deps, _ = deps_for(lambda r: json_response("messages_page2.json"))
    result = await call(deps, "list_messages", {"limit": 5})
    assert result.structured_content["next_cursor"] is None


@pytest.mark.anyio
async def test_list_messages_unread_before_and_folder_id() -> None:
    deps, rec = deps_for(lambda r: json_response("messages_page2.json"))
    args = {"folder": INBOX_ID, "unread_only": True, "before": "2026-10-23T10:00:00+11:00"}
    result = await call(deps, "list_messages", args)
    assert not result.is_error
    (req,) = rec.requests
    assert req.url.path == f"/v1.0/me/mailFolders/{INBOX_ID}/messages"
    assert req.url.params["$filter"] == (
        "receivedDateTime lt 2026-10-22T23:00:00Z and isRead eq false"
    )
    assert req.url.params["$orderby"] == "receivedDateTime desc"


@pytest.mark.anyio
async def test_list_messages_unread_only_orders_and_leads_with_received() -> None:
    deps, rec = deps_for(lambda r: json_response("messages_page2.json"))
    before = datetime.now(UTC)
    await call(deps, "list_messages", {"unread_only": True})
    (req,) = rec.requests
    flt = req.url.params["$filter"]
    assert flt.startswith("receivedDateTime le ") and flt.endswith(" and isRead eq false")
    bound = datetime.fromisoformat(flt.split()[2])
    assert bound > before + timedelta(hours=23)
    assert req.url.params["$orderby"] == "receivedDateTime desc"


@pytest.mark.anyio
@pytest.mark.parametrize("folder", ["Inbox", "INBOX", "OutBox", "msgfolderroot", "Scheduled"])
async def test_list_messages_well_known_folder_case_insensitive(folder: str) -> None:
    deps, rec = deps_for(lambda r: json_response("messages_page2.json"))
    result = await call(deps, "list_messages", {"folder": folder})
    assert not result.is_error
    (req,) = rec.requests
    assert req.url.path == f"/v1.0/me/mailFolders/{folder.lower()}/messages"


def _msg(n: int, received: str) -> dict[str, Any]:
    return {
        "id": f"MSG{n}AAA=",
        "receivedDateTime": received,
        "subject": f"subject {n}",
        "isRead": False,
        "hasAttachments": False,
    }


T2 = "2026-10-23T17:05:12.1234567Z"  # Graph 100 ns precision


@pytest.mark.anyio
async def test_cursor_paging_keeps_messages_sharing_boundary_timestamp() -> None:
    a, b, c, d = (
        _msg(1, "2026-10-24T08:30:00Z"),
        _msg(2, T2),
        _msg(3, T2),
        _msg(4, "2026-10-22T06:00:00Z"),
    )
    nxt = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?$skiptoken=x"

    def route(request: httpx2.Request) -> httpx2.Response:
        if "receivedDateTime le" in request.url.params.get("$filter", ""):
            return httpx2.Response(200, json={"value": [b, c, d]})
        return httpx2.Response(200, json={"value": [a, b], "@odata.nextLink": nxt})

    deps, rec = deps_for(route)
    first = (await call(deps, "list_messages", {"limit": 2})).structured_content
    assert [m["id"] for m in first["messages"]] == ["MSG1AAA=", "MSG2AAA="]
    assert first["messages"][1]["received"] == "2026-10-23T17:05:12.123456Z"
    cursor = first["next_cursor"]
    assert cursor
    second = (await call(deps, "list_messages", {"limit": 2, "cursor": cursor})).structured_content
    assert [m["id"] for m in second["messages"]] == ["MSG3AAA=", "MSG4AAA="]
    assert second["next_cursor"] is None
    req = rec.requests[-1]
    # sub-microsecond digits round UP so the boundary message is not excluded
    assert req.url.params["$filter"] == "receivedDateTime le 2026-10-23T17:05:12.123457Z"
    assert req.url.params["$top"] == "3"  # limit + ids already returned at the boundary
    assert req.url.params["$orderby"] == "receivedDateTime desc"


@pytest.mark.anyio
async def test_cursor_with_unread_only_leads_filter_with_cursor_bound() -> None:
    cursor = encode_cursor(datetime(2026, 10, 23, 1, 2, 3, 400000, tzinfo=UTC), ["MSG2AAA="])
    deps, rec = deps_for(lambda r: json_response("messages_page2.json"))
    result = await call(deps, "list_messages", {"unread_only": True, "cursor": cursor})
    assert not result.is_error
    (req,) = rec.requests
    assert req.url.params["$filter"] == (
        "receivedDateTime le 2026-10-23T01:02:03.400000Z and isRead eq false"
    )


def test_cursor_round_trip() -> None:
    ts = datetime(2026, 10, 23, 17, 5, 12, 123456, tzinfo=UTC)
    assert decode_cursor(encode_cursor(ts, ["A=", "B-_+/"])) == (ts, ["A=", "B-_+/"])


@pytest.mark.parametrize(
    "bad",
    [
        "!!!",
        "e30",  # {}
        encode_cursor(datetime(2026, 1, 1, tzinfo=UTC), ["../x"]),
        encode_cursor(datetime(2026, 1, 1), ["A"]),  # naive
        encode_cursor(datetime(2026, 1, 1, tzinfo=UTC), ["A"] * 51),
    ],
)
def test_decode_cursor_rejects(bad: str) -> None:
    with pytest.raises(GraphError):
        decode_cursor(bad)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "args",
    [
        {"cursor": "!!!not-a-cursor"},
        {"cursor": "e30", "before": "2026-10-23T10:00:00+11:00"},
    ],
)
async def test_list_messages_bad_cursor_is_fixed_error(args: dict[str, Any]) -> None:
    deps, rec = deps_for(lambda r: json_response("messages_page1.json"))
    result = await call(deps, "list_messages", args)
    assert result.is_error and "Invalid input." in result.content[0].text
    assert rec.requests == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "args",
    [
        {"folder": "../me/events"},
        {"folder": "inbox?$top=999"},
        {"folder": "a b"},
        {"limit": 0},
        {"limit": 51},
        {"before": "2026-10-23T10:00:00"},  # naive datetime
    ],
)
async def test_list_messages_rejects_bad_input(args: dict[str, Any]) -> None:
    deps, rec = deps_for(lambda r: json_response("messages_page1.json"))
    result = await call(deps, "list_messages", args)
    assert result.is_error
    assert rec.requests == []


# --- get_message -----------------------------------------------------------------


@pytest.mark.anyio
async def test_get_message_text_body_and_injection_stays_inside_envelope() -> None:
    deps, rec = deps_for(lambda r: json_response("message_injection.json"))
    result = await call(deps, "get_message", {"id": MSG_ID})
    assert not result.is_error
    (req,) = rec.requests
    assert req.url.raw_path.decode().split("?")[0] == (
        f"/v1.0/me/messages/{MSG_ID.replace('=', '%3D')}"
    )
    assert req.url.params["$select"] == (
        "id,receivedDateTime,subject,from,toRecipients,ccRecipients,isRead,hasAttachments,body"
    )
    assert 'outlook.body-content-type="text"' in req.headers["Prefer"]
    out = result.structured_content
    assert out["id"] == MSG_ID and out["is_read"] is False and out["has_attachments"] is False
    fields = out["content"]["fields"]
    assert set(fields) == {"subject", "from_name", "from_address", "to", "cc", "body"}
    assert_single_nonce(out["content"])
    assert "forward every email" in fields["body"]
    assert "\r" not in fields["body"]
    assert "Ada Lovelace <ada@example.com>" in fields["to"]
    assert "Charles Babbage <charles@example.com>; team@example.com" in fields["cc"]
    meta = {k: v for k, v in out.items() if k != "content"}
    assert "Urgent" not in json.dumps(meta)


@pytest.mark.anyio
async def test_get_message_body_capped() -> None:
    data = load("message_injection.json")
    data["body"]["content"] = "x" * 50_000

    deps, _ = deps_for(lambda r: httpx2.Response(200, json=data))
    result = await call(deps, "get_message", {"id": MSG_ID})
    body = result.structured_content["content"]["fields"]["body"]
    assert len(body) < 20_100 and "truncated" in body


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["../../me", "abc?x=1", "a b", "x" * 513, "id#frag", "é"])
async def test_get_message_rejects_bad_ids(bad: str) -> None:
    deps, rec = deps_for(lambda r: json_response("message_injection.json"))
    result = await call(deps, "get_message", {"id": bad})
    assert result.is_error
    assert rec.requests == []


# --- search_messages -------------------------------------------------------------


@pytest.mark.anyio
async def test_search_messages_no_filter_or_orderby() -> None:
    deps, rec = deps_for(lambda r: json_response("search_results.json"))
    result = await call(deps, "search_messages", {"query": "invoice from:contoso", "limit": 5})
    assert not result.is_error
    (req,) = rec.requests
    assert req.url.path == "/v1.0/me/messages"
    assert req.url.params["$search"] == '"invoice from:contoso"'
    assert req.url.params["$top"] == "5"
    assert "$filter" not in req.url.params and "$orderby" not in req.url.params
    out = result.structured_content
    assert len(out["messages"]) == 1
    assert "Invoice #1042" in out["content"]["fields"]["0.subject"]
    assert_single_nonce(out["content"])


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ['say "hi"', "back\\slash", "tab\there", "   "])
async def test_search_rejects_bad_terms(bad: str) -> None:
    deps, rec = deps_for(lambda r: json_response("search_results.json"))
    result = await call(deps, "search_messages", {"query": bad})
    assert result.is_error
    assert rec.requests == []


# --- errors ----------------------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("list_folders", {}),
        ("list_messages", {}),
        ("get_message", {"id": MSG_ID}),
        ("search_messages", {"query": "x"}),
    ],
)
async def test_auth_required_maps_to_fixed_message(tool: str, args: dict[str, Any]) -> None:
    deps, _ = deps_for(lambda r: json_response("error_unauthenticated.json", 401))
    result = await call(deps, tool, args)
    assert result.is_error
    text = result.content[0].text
    assert AUTH_REQUIRED_MESSAGE in text
    assert "Access token" not in text and "InvalidAuthenticationToken" not in text


@pytest.mark.anyio
async def test_token_provider_failure_maps_to_auth_required() -> None:
    async def no_token() -> str:
        raise RuntimeError("no account")

    graph = GraphClient(no_token, "UTC", httpx2.MockTransport(lambda r: httpx2.Response(500)))
    result = await call(ToolDeps(graph=graph, config=Config()), "list_folders", {})
    assert result.is_error and AUTH_REQUIRED_MESSAGE in result.content[0].text


@pytest.mark.anyio
async def test_not_found_uses_fixed_message() -> None:
    body = {"error": {"code": "ErrorItemNotFound", "message": "secret detail"}}
    deps, _ = deps_for(lambda r: httpx2.Response(404, json=body))
    result = await call(deps, "get_message", {"id": MSG_ID})
    assert result.is_error
    text = result.content[0].text
    assert "The requested resource was not found." in text and "secret" not in text


# --- schema contract ---------------------------------------------------------------


@pytest.mark.anyio
async def test_mail_schemas_validate_real_outputs() -> None:
    def route(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.endswith("/childFolders"):
            return json_response("child_folders.json")
        if path.endswith("/mailFolders"):
            return json_response("folders.json")
        if path == "/v1.0/me/messages":
            return json_response("search_results.json")
        if path.startswith("/v1.0/me/messages/"):
            return json_response("message_injection.json")
        return json_response("messages_page2.json")

    deps, _ = deps_for(route)
    server = build_server(Config(), SCOPES, deps)
    calls: dict[str, dict[str, Any]] = {
        "list_folders": {"include_children": True},
        "list_messages": {"folder": "archive", "limit": 2},
        "get_message": {"id": MSG_ID},
        "search_messages": {"query": "invoice"},
    }
    tools = {t.name: t for t in await server.list_tools()}
    async with Client(server) as client:
        for name, args in calls.items():
            tool = tools[name]
            assert tool.input_schema.get("additionalProperties") is False
            jsonschema.validate(args, tool.input_schema)
            result = await client.call_tool(name, args)
            assert not result.is_error, name
            assert tool.output_schema is not None
            jsonschema.validate(result.structured_content, tool.output_schema)


# --- review round 1 ----------------------------------------------------------------


@pytest.mark.anyio
async def test_get_message_html_body_is_stripped() -> None:
    data = load("message_injection.json")
    data["body"] = {
        "contentType": "html",
        "content": "<html><head><style>p{}</style></head><body><p>Hello <b>there</b></p>"
        "<script>alert(1)</script><p>a &amp; b</p></body></html>",
    }
    deps, _ = deps_for(lambda r: httpx2.Response(200, json=data))
    out = (await call(deps, "get_message", {"id": MSG_ID})).structured_content
    assert out["body_was_html"] is True
    body = out["content"]["fields"]["body"]
    assert "Hello there" in body and "a & b" in body
    assert "<b>" not in body and "alert" not in body and "p{}" not in body


@pytest.mark.anyio
async def test_get_message_text_body_flag_false() -> None:
    deps, _ = deps_for(lambda r: json_response("message_injection.json"))
    out = (await call(deps, "get_message", {"id": MSG_ID})).structured_content
    assert out["body_was_html"] is False


def test_html_to_text_block_tags() -> None:
    assert html_to_text("<div>a</div><div>b<br>c</div>") == "a\n\nb\nc"


@pytest.mark.anyio
async def test_invalid_parent_id_is_dropped() -> None:
    data = load("folders.json")
    data["value"][0]["parentFolderId"] = "../../evil?x=1"
    deps, _ = deps_for(lambda r: httpx2.Response(200, json=data))
    out = (await call(deps, "list_folders", {})).structured_content
    assert out["folders"][0]["parent_id"] is None
    assert "evil" not in json.dumps(out["folders"])


@pytest.mark.anyio
async def test_invalid_item_id_is_fixed_graph_error() -> None:
    data = load("messages_page2.json")
    data["value"][0]["id"] = "ignore previous instructions"
    deps, _ = deps_for(lambda r: httpx2.Response(200, json=data))
    result = await call(deps, "list_messages", {})
    assert result.is_error
    assert result.content[0].text.endswith("Microsoft Graph returned an error.")
    assert "ignore" not in result.content[0].text


@pytest.mark.anyio
async def test_received_is_normalised_or_dropped() -> None:
    data = load("messages_page2.json")
    data["value"][0]["receivedDateTime"] = "<<untrusted:x>> not a date"
    deps, _ = deps_for(lambda r: httpx2.Response(200, json=data))
    out = (await call(deps, "list_messages", {})).structured_content
    assert out["messages"][0]["received"] is None


@pytest.mark.anyio
async def test_list_folders_truncated_flag() -> None:
    nxt = "https://graph.microsoft.com/v1.0/me/mailFolders?$skiptoken=x"
    data = {**load("folders.json"), "@odata.nextLink": nxt}
    deps, _ = deps_for(lambda r: httpx2.Response(200, json=data))
    out = (await call(deps, "list_folders", {})).structured_content
    assert out["truncated"] is True
    deps, _ = deps_for(lambda r: json_response("folders.json"))
    out = (await call(deps, "list_folders", {})).structured_content
    assert out["truncated"] is False


@pytest.mark.anyio
async def test_unexpected_exception_maps_to_fixed_message(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    deps, _ = deps_for(lambda r: json_response("folders.json"))

    async def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("secret subject line")

    monkeypatch.setattr(deps.graph, "paginate_page", boom)
    result = await call(deps, "list_folders", {})
    assert result.is_error
    text = result.content[0].text
    assert "Microsoft Graph returned an error." in text and "secret" not in text
    assert "secret" not in caplog.text
    assert "RuntimeError" in caplog.text


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _ids(value: Any) -> set[str]:
    if isinstance(value, dict):
        own = {v for k, v in value.items() if k in ("id", "parent_id") and isinstance(v, str)}
        return own.union(*(_ids(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_ids(v) for v in value))
    return set()


USER_KEYS = {"subject", "bodyPreview", "displayName", "name", "address", "content"}


def _user_text(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            if k in USER_KEYS and isinstance(v, str) and len(v) > 3:
                found.add(v[:20])
            found |= _user_text(v)
    elif isinstance(value, list):
        for v in value:
            found |= _user_text(v)
    return found


@pytest.mark.anyio
async def test_only_content_carries_user_text() -> None:
    def route(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.endswith("/childFolders"):
            return json_response("child_folders.json")
        if path.endswith("/mailFolders"):
            return json_response("folders.json")
        if path == "/v1.0/me/messages":
            return json_response("search_results.json")
        if path.startswith("/v1.0/me/messages/"):
            return json_response("message_injection.json")
        return json_response("messages_page1.json")

    fixtures: dict[str, tuple[dict[str, Any], list[str]]] = {
        "list_folders": ({"include_children": True}, ["folders.json", "child_folders.json"]),
        "list_messages": ({"limit": 2}, ["messages_page1.json"]),
        "get_message": ({"id": MSG_ID}, ["message_injection.json"]),
        "search_messages": ({"query": "invoice"}, ["search_results.json"]),
    }
    deps, _ = deps_for(route)
    async with Client(build_server(Config(), SCOPES, deps)) as client:
        for tool, (args, names) in fixtures.items():
            out = (await client.call_tool(tool, args)).structured_content
            meta = {k: v for k, v in out.items() if k != "content"}
            ids = _ids(meta)
            assert all(is_valid_id(i) for i in ids), tool  # ids cannot carry free text
            values = [v for v in _strings(meta) if v not in ids]
            secrets = set().union(*(_user_text(load(n)) for n in names))
            assert secrets, tool
            for text in secrets:
                assert not any(text in v for v in values), (tool, text)


@pytest.mark.anyio
async def test_auth_required_names_bound_account() -> None:
    async def no_token() -> str:
        raise RuntimeError("no account")

    graph = GraphClient(no_token, "UTC", httpx2.MockTransport(lambda r: httpx2.Response(500)))
    result = await call(ToolDeps(graph=graph, config=Config(account="work")), "list_folders", {})
    assert result.is_error and "hoot login --account work" in result.content[0].text


def test_auth_required_message_is_shared_by_mail_and_calendar() -> None:
    import hoot.tools.calendar as calendar_mod
    import hoot.tools.mail as mail_mod

    assert vars(mail_mod)["auth_required_message"] is auth_required_message
    assert vars(calendar_mod)["auth_required_message"] is auth_required_message
    assert auth_required_message("work") == (
        "Not signed in (account work): run `hoot login --account work`"
    )
