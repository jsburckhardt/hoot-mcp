"""move_messages tool, gating and the write surface (ADR-20261107-mail-move)."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from typing import Any

import httpx2
import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer

from hoot.config import Config
from hoot.graph import GRAPH_BASE_URL, GraphClient
from hoot.server import build_server
from hoot.tools.deps import ToolDeps

from .test_mail_mark import ARGS as MARK_ARGS

READ = frozenset({"Mail.Read", "Calendars.Read", "offline_access"})
RW = frozenset({"Mail.ReadWrite", "Calendars.Read", "offline_access"})
ON = Config(allow_mail_move=True, mail_move_folders=("ole", "Receipts 2026"), account="work")
MSG = "FAKEId000000000000000000000000000000000000000000000000000000000000000000021="
FOLDER_ID = "FAKEFolder00000000000000000000000000000000000000000000000000000000000000001="
NEW_ID = "FAKENew0000000000000000000000000000000000000000000000000000000000000000001="
READ_TOOLS = {"list_folders", "list_messages", "get_message", "search_messages"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Rec:
    """Mock Graph: folder lookup + move. ``status`` maps a message id to an HTTP status."""

    def __init__(
        self,
        status: dict[str, int] | None = None,
        folders: list[dict[str, Any]] | None = None,
        new_id: Any = NEW_ID,
    ) -> None:
        self.requests: list[httpx2.Request] = []
        self.status = status or {}
        self.folders = [{"id": FOLDER_ID, "displayName": "ole"}] if folders is None else folders
        self.new_id = new_id

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.method == "GET":
            if request.url.path.endswith("/me/mailFolders") and "$filter" in request.url.params:
                return httpx2.Response(200, json={"value": self.folders})
            return httpx2.Response(200, json={"value": []})
        mid = request.url.path.rsplit("/", 2)[-2]
        code = self.status.get(mid, 201)
        body = {"id": self.new_id, "subject": "private subject", "bodyPreview": "secret body"}
        return httpx2.Response(code, json=body)

    def deps(self, config: Config) -> ToolDeps:
        async def token() -> str:
            return "test-token"

        graph = GraphClient(token, "UTC", httpx2.MockTransport(self.handler))
        return ToolDeps(graph=graph, config=config)

    @property
    def posts(self) -> list[httpx2.Request]:
        return [r for r in self.requests if r.method == "POST"]


async def _names(server: MCPServer) -> set[str]:
    return {t.name for t in await server.list_tools()}


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


# --- gating (AC-1) -------------------------------------------------------------


@pytest.mark.anyio
async def test_absent_without_flag() -> None:
    cfg = Config(mail_move_folders=("ole",))
    names = await _names(build_server(cfg, RW, Rec().deps(cfg)))
    assert "move_messages" not in names
    assert names >= READ_TOOLS


@pytest.mark.anyio
async def test_absent_with_flag_but_no_scope_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="hoot")
    names = await _names(build_server(ON, READ, Rec().deps(ON)))
    assert "move_messages" not in names
    assert names >= READ_TOOLS
    (msg,) = _warnings(caplog)
    assert "HOOT_ALLOW_MAIL_MOVE" in msg and "hoot login --account work" in msg
    assert "ole" not in msg


@pytest.mark.anyio
async def test_absent_with_empty_allowlist_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="hoot")
    cfg = Config(allow_mail_move=True)
    names = await _names(build_server(cfg, RW, Rec().deps(cfg)))
    assert "move_messages" not in names
    (msg,) = _warnings(caplog)
    assert "HOOT_ALLOW_MAIL_MOVE" in msg and "HOOT_MAIL_MOVE_FOLDERS" in msg


@pytest.mark.anyio
async def test_absent_when_over_scoped_warns(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="hoot")
    names = await _names(build_server(ON, RW | {"Mail.Send"}, Rec().deps(ON)))
    assert "move_messages" not in names
    (msg,) = _warnings(caplog)
    assert "HOOT_ALLOW_MAIL_MOVE" in msg and "exceed" in msg


@pytest.mark.anyio
async def test_present_with_flag_scope_and_allowlist_and_annotations() -> None:
    server = build_server(ON, RW, Rec().deps(ON))
    tools = {t.name: t for t in await server.list_tools()}
    assert READ_TOOLS | {"move_messages"} <= set(tools)
    assert "mark_read" not in tools
    ann = tools["move_messages"].annotations
    assert ann is not None
    assert ann.read_only_hint is False
    assert ann.destructive_hint is False
    assert ann.idempotent_hint is False
    assert ann.open_world_hint is True
    desc = tools["move_messages"].description or ""
    assert "configured folders" in desc and "never message content" in desc


@pytest.mark.anyio
async def test_mark_and_move_together_share_the_scope() -> None:
    cfg = replace(ON, allow_mail_mark=True)
    names = await _names(build_server(cfg, RW, Rec().deps(cfg)))
    assert {"mark_read", "move_messages"} <= names


# --- calls ---------------------------------------------------------------------


async def _call(rec: Rec, args: dict[str, Any], config: Config = ON) -> Any:
    async with Client(build_server(config, RW, rec.deps(config))) as client:
        return await client.call_tool("move_messages", args)


@pytest.mark.anyio
async def test_move_ok_not_found_error_and_no_content() -> None:
    rec = Rec({"missing1": 404, "boom1": 500})
    result = await _call(rec, {"ids": [MSG, "missing1", "boom1"], "folder": "OLE"})
    assert not result.is_error
    out = result.structured_content
    assert out == {
        "results": [
            {"id": MSG, "status": "ok", "error_code": None, "new_id": NEW_ID},
            {"id": "missing1", "status": "not_found", "error_code": None, "new_id": None},
            {"id": "boom1", "status": "error", "error_code": "graph_error", "new_id": None},
        ],
        "moved": 1,
    }
    dumped = json.dumps(out)
    assert "private subject" not in dumped and "secret body" not in dumped
    (lookup,) = [r for r in rec.requests if r.method == "GET"]
    assert lookup.url.path == "/v1.0/me/mailFolders"
    assert lookup.url.params["$filter"] == "displayName eq 'ole'"  # configured spelling
    assert [str(r.url) for r in rec.posts] == [
        f"{GRAPH_BASE_URL}/me/messages/{m}/move" for m in (MSG, "missing1", "boom1")
    ]
    assert [json.loads(r.content) for r in rec.posts] == [{"destinationId": FOLDER_ID}] * 3


@pytest.mark.anyio
@pytest.mark.parametrize("folder", ["Inbox", "DeletedItems", "deleteditems", FOLDER_ID, "ole ", ""])
async def test_non_allowlisted_folder_rejected_before_any_request(folder: str) -> None:
    rec = Rec()
    result = await _call(rec, {"ids": [MSG], "folder": folder})
    assert result.is_error
    assert rec.requests == []


@pytest.mark.anyio
async def test_folder_with_space_is_matched_case_insensitively() -> None:
    rec = Rec(folders=[{"id": FOLDER_ID, "displayName": "Receipts 2026"}])
    result = await _call(rec, {"ids": [MSG], "folder": "receipts 2026"})
    assert not result.is_error
    (lookup,) = [r for r in rec.requests if r.method == "GET"]
    assert lookup.url.params["$filter"] == "displayName eq 'Receipts 2026'"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "folders",
    [
        [],
        [{"id": FOLDER_ID, "displayName": "ole"}, {"id": "Other1=", "displayName": "OLE"}],
        [{"id": FOLDER_ID, "displayName": "other"}],  # filter result re-checked
        [{"id": "bad/id", "displayName": "ole"}],
        [{"id": "", "displayName": "ole"}],
        [{"displayName": "ole"}],
        ["ole"],
    ],
)
async def test_folder_not_resolved_exactly_once_errors_without_moving(
    folders: list[Any],
) -> None:
    rec = Rec(folders=folders)
    result = await _call(rec, {"ids": [MSG], "folder": "ole"})
    assert result.is_error
    assert rec.posts == []
    assert "bad/id" not in str(result.content)


@pytest.mark.anyio
@pytest.mark.parametrize("bad_new_id", [None, "", "a/b", "x y", 5])
async def test_invalid_new_id_from_graph_reports_error(bad_new_id: Any) -> None:
    rec = Rec(new_id=bad_new_id)
    result = await _call(rec, {"ids": [MSG], "folder": "ole"})
    assert not result.is_error
    (res,) = result.structured_content["results"]
    assert (res["status"], res["error_code"], res["new_id"]) == ("error", "graph_error", None)


@pytest.mark.anyio
async def test_cap_is_50() -> None:
    rec = Rec()
    ok = await _call(rec, {"ids": [f"id{i}" for i in range(50)], "folder": "ole"})
    assert not ok.is_error and ok.structured_content["moved"] == 50
    rec = Rec()
    too_many = await _call(rec, {"ids": [f"id{i}" for i in range(51)], "folder": "ole"})
    assert too_many.is_error and rec.requests == []
    empty = await _call(rec, {"ids": [], "folder": "ole"})
    assert empty.is_error and rec.requests == []


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["../x", "a b", "a?b", "a/b", "?", "#", "%2F", "..", "x" * 513, ""])
async def test_invalid_id_rejected_before_any_request(bad: str) -> None:
    rec = Rec()
    result = await _call(rec, {"ids": [MSG, bad], "folder": "ole"})
    assert result.is_error
    assert rec.requests == []


@pytest.mark.anyio
async def test_duplicate_ids_rejected_before_any_request() -> None:
    rec = Rec()
    result = await _call(rec, {"ids": [MSG, MSG], "folder": "ole"})
    assert result.is_error and rec.requests == []


@pytest.mark.anyio
async def test_unknown_argument_rejected() -> None:
    rec = Rec()
    result = await _call(rec, {"ids": [MSG], "folder": "ole", "destinationId": FOLDER_ID})
    assert result.is_error and rec.requests == []


@pytest.mark.anyio
async def test_auth_required_on_lookup_is_sign_in_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, json={})

    async def token() -> str:
        return "test-token"

    graph = GraphClient(token, "UTC", httpx2.MockTransport(handler))
    async with Client(build_server(ON, RW, ToolDeps(graph=graph, config=ON))) as client:
        result = await client.call_tool("move_messages", {"ids": [MSG], "folder": "ole"})
    assert result.is_error
    assert "hoot login --account work" in str(result.content)


@pytest.mark.anyio
async def test_auth_required_first_is_sign_in_error() -> None:
    rec = Rec({MSG: 401})
    result = await _call(rec, {"ids": [MSG, "other1"], "folder": "ole"})
    assert result.is_error
    assert "hoot login --account work" in str(result.content)
    assert len(rec.posts) == 1


@pytest.mark.anyio
async def test_auth_required_midway_stops_requests() -> None:
    rec = Rec({"lost1": 401})
    result = await _call(rec, {"ids": [MSG, "lost1", "later1"], "folder": "ole"})
    assert not result.is_error
    codes = [(r["status"], r["error_code"]) for r in result.structured_content["results"]]
    assert codes == [("ok", None), ("error", "auth_required"), ("error", "auth_required")]
    assert len(rec.posts) == 2


@pytest.mark.anyio
async def test_503_is_not_retried() -> None:
    rec = Rec({MSG: 503})
    result = await _call(rec, {"ids": [MSG], "folder": "ole"})
    (res,) = result.structured_content["results"]
    assert (res["status"], res["error_code"]) == ("error", "throttled")
    assert len(rec.posts) == 1


@pytest.mark.anyio
async def test_overall_deadline_marks_leftovers_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import hoot.tools.mail_move as mm

    monkeypatch.setattr(mm, "MOVE_DEADLINE_S", 0.2)
    posts: list[str] = []

    async def slow(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json={"value": [{"id": FOLDER_ID, "displayName": "ole"}]})
        posts.append(request.url.path)
        if len(posts) > 1:
            await asyncio.sleep(5)
        return httpx2.Response(201, json={"id": NEW_ID})

    async def token() -> str:
        return "test-token"

    graph = GraphClient(token, "UTC", httpx2.MockTransport(slow))
    server = build_server(ON, RW, ToolDeps(graph=graph, config=ON))
    async with Client(server) as client:
        result = await client.call_tool(
            "move_messages", {"ids": [MSG, "slow1", "later1"], "folder": "ole"}
        )
    assert not result.is_error
    codes = [(r["status"], r["error_code"]) for r in result.structured_content["results"]]
    assert codes == [("ok", None), ("error", "timeout"), ("error", "timeout")]
    assert result.structured_content["moved"] == 1
    assert len(posts) == 2


async def _no_sleep(_s: float) -> None:
    return None


def _graph(handler: Any, deadline: float = 60.0) -> GraphClient:
    async def token() -> str:
        return "test-token"

    return GraphClient(
        token, "UTC", httpx2.MockTransport(handler), sleep=_no_sleep, deadline=deadline
    )


GRAPH_TEXT = "s3cr3t-graph-text"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("kind", "code"), [(500, "graph_error"), (429, "throttled"), ("timeout", "timeout")]
)
async def test_folder_lookup_failure_is_fixed_error_without_post(kind: Any, code: str) -> None:
    requests: list[httpx2.Request] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if kind == "timeout":
            await asyncio.sleep(5)
        body = {"error": {"code": GRAPH_TEXT, "message": GRAPH_TEXT}}
        return httpx2.Response(kind if isinstance(kind, int) else 200, json=body)

    graph = _graph(handler, deadline=0.2)
    async with Client(build_server(ON, RW, ToolDeps(graph=graph, config=ON))) as client:
        result = await client.call_tool("move_messages", {"ids": [MSG], "folder": "ole"})
    assert result.is_error
    text = str(result.content)
    assert f"folder lookup failed ({code}); no message was moved" in text
    assert GRAPH_TEXT not in text and "Traceback" not in text
    assert requests and all(r.method == "GET" for r in requests)


@pytest.mark.anyio
async def test_three_ids_middle_500_is_ok_error_ok() -> None:
    rec = Rec({"boom1": 500})
    result = await _call(rec, {"ids": [MSG, "boom1", "last1"], "folder": "ole"})
    assert not result.is_error
    out = result.structured_content
    codes = [(r["status"], r["error_code"]) for r in out["results"]]
    assert codes == [("ok", None), ("error", "graph_error"), ("ok", None)]
    assert out["moved"] == 2
    assert len(rec.posts) == 3


@pytest.mark.anyio
async def test_timeout_after_post_is_error_outcome_unknown() -> None:
    posts: list[str] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json={"value": [{"id": FOLDER_ID, "displayName": "ole"}]})
        posts.append(request.url.path)
        await asyncio.sleep(5)  # POST sent, no answer: outcome unknown
        return httpx2.Response(201, json={"id": NEW_ID})

    graph = _graph(handler, deadline=0.2)
    async with Client(build_server(ON, RW, ToolDeps(graph=graph, config=ON))) as client:
        result = await client.call_tool("move_messages", {"ids": [MSG], "folder": "ole"})
    assert not result.is_error
    (res,) = result.structured_content["results"]
    assert (res["status"], res["error_code"], res["new_id"]) == ("error", "timeout", None)
    assert result.structured_content["moved"] == 0
    assert len(posts) == 1  # not retried


@pytest.mark.anyio
async def test_logs_count_only(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="hoot")
    await _call(Rec({"missing1": 404}), {"ids": [MSG, "missing1"], "folder": "ole"})
    info = [r.getMessage() for r in caplog.records if "move_messages moved" in r.getMessage()]
    assert info == ["move_messages moved 1 message(s)"]
    for record in caplog.records:
        text = record.getMessage()
        assert MSG not in text and NEW_ID not in text and FOLDER_ID not in text
        assert "'ole'" not in text and "Receipts" not in text  # no folder names


# --- the whole write surface with every flag on ----------------------------------


@pytest.mark.anyio
async def test_only_non_get_requests_are_mark_patch_and_move_post() -> None:
    cfg = replace(ON, allow_mail_mark=True, allow_calendar_write=True)
    rec = Rec()
    server = build_server(cfg, RW, rec.deps(cfg))
    args = {**MARK_ARGS, "move_messages": {"ids": [MSG], "folder": "ole"}}
    names = await _names(server)
    assert names == set(args), "new tool: add it to ARGS so its requests are scanned"
    async with Client(server) as client:
        for name in sorted(names):
            before = len(rec.requests)
            await client.call_tool(name, args[name])
            assert len(rec.requests) > before, f"{name} sent no request"
    non_get = [r for r in rec.requests if r.method != "GET"]
    assert sorted(r.method for r in non_get) == ["PATCH", "POST"]
    (post,) = rec.posts
    assert str(post.url) == f"{GRAPH_BASE_URL}/me/messages/{MSG}/move"
    assert json.loads(post.content) == {"destinationId": FOLDER_ID}
    assert post.headers["content-type"] == "application/json"
