"""mark_read tool, gating and the only-write guarantee (ADR-20261029-mail-mark)."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import httpx2
import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer

from hoot.config import Config
from hoot.graph import GRAPH_BASE_URL, GraphClient
from hoot.server import build_server
from hoot.tools.deps import ToolDeps

READ = frozenset({"Mail.Read", "Calendars.Read", "offline_access"})
MARK = frozenset({"Mail.ReadWrite", "Calendars.Read", "offline_access"})
ON = Config(allow_mail_mark=True, account="work")
MSG = "FAKEId000000000000000000000000000000000000000000000000000000000000000000021="
READ_TOOLS = {"list_folders", "list_messages", "get_message", "search_messages"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Rec:
    def __init__(self, status: dict[str, int] | None = None) -> None:
        self.requests: list[httpx2.Request] = []
        self.status = status or {}

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        mid = request.url.path.rsplit("/", 1)[-1]
        code = self.status.get(mid, 200)
        if code == 200 and request.method == "GET":
            return httpx2.Response(200, json={"value": []})
        return httpx2.Response(code, json={"id": mid, "subject": "private subject"})

    def deps(self, config: Config) -> ToolDeps:
        async def token() -> str:
            return "test-token"

        graph = GraphClient(token, "UTC", httpx2.MockTransport(self.handler))
        return ToolDeps(graph=graph, config=config)


async def _names(server: MCPServer) -> set[str]:
    return {t.name for t in await server.list_tools()}


@pytest.mark.anyio
async def test_absent_without_flag() -> None:
    names = await _names(build_server(Config(), MARK, Rec().deps(Config())))
    assert "mark_read" not in names
    assert names >= READ_TOOLS  # Mail.ReadWrite also covers reads


@pytest.mark.anyio
async def test_absent_with_flag_but_no_scope_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="hoot")
    names = await _names(build_server(ON, READ, Rec().deps(ON)))
    assert "mark_read" not in names
    assert names >= READ_TOOLS
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    msg = warnings[0].getMessage()
    assert "HOOT_ALLOW_MAIL_MARK" in msg
    assert "hoot login --account work" in msg
    assert "@" not in msg


@pytest.mark.anyio
async def test_present_with_flag_and_scope_and_annotations() -> None:
    server = build_server(ON, MARK, Rec().deps(ON))
    tools = {t.name: t for t in await server.list_tools()}
    assert READ_TOOLS | {"mark_read"} <= set(tools)
    ann = tools["mark_read"].annotations
    assert ann is not None
    assert ann.read_only_hint is False
    assert ann.destructive_hint is False
    assert ann.idempotent_hint is True
    assert ann.open_world_hint is True


@pytest.mark.anyio
async def test_absent_when_over_scoped() -> None:
    names = await _names(build_server(ON, MARK | {"Mail.Send"}, Rec().deps(ON)))
    assert "mark_read" not in names


async def _call(rec: Rec, args: dict[str, Any]) -> Any:
    async with Client(build_server(ON, MARK, rec.deps(ON))) as client:
        return await client.call_tool("mark_read", args)


@pytest.mark.anyio
async def test_mark_read_ok_and_not_found() -> None:
    rec = Rec({"missing1": 404, "boom1": 500})
    result = await _call(rec, {"ids": [MSG, "missing1", "boom1"], "read": False})
    assert not result.is_error
    out = result.structured_content
    assert out == {
        "results": [
            {"id": MSG, "status": "ok", "error_code": None},
            {"id": "missing1", "status": "not_found", "error_code": None},
            {"id": "boom1", "status": "error", "error_code": "graph_error"},
        ],
        "updated": 1,
    }
    assert "private subject" not in json.dumps(out)
    assert [json.loads(r.content) for r in rec.requests] == [{"isRead": False}] * 3
    assert {r.method for r in rec.requests} == {"PATCH"}


@pytest.mark.anyio
async def test_cap_is_50() -> None:
    rec = Rec()
    ok = await _call(rec, {"ids": [f"id{i}" for i in range(50)]})
    assert not ok.is_error and ok.structured_content["updated"] == 50
    rec = Rec()
    too_many = await _call(rec, {"ids": [f"id{i}" for i in range(51)]})
    assert too_many.is_error and rec.requests == []
    empty = await _call(rec, {"ids": []})
    assert empty.is_error and rec.requests == []


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["../x", "a b", "a?b", "x" * 513, ""])
async def test_invalid_id_rejected_before_any_request(bad: str) -> None:
    rec = Rec()
    result = await _call(rec, {"ids": [MSG, bad]})
    assert result.is_error
    assert rec.requests == []
    assert bad not in str(result.content) or bad == ""


@pytest.mark.anyio
async def test_duplicate_ids_rejected_before_any_request() -> None:
    rec = Rec()
    result = await _call(rec, {"ids": [MSG, MSG]})
    assert result.is_error and rec.requests == []


@pytest.mark.anyio
async def test_auth_required_first_is_sign_in_error() -> None:
    rec = Rec({MSG: 401})
    result = await _call(rec, {"ids": [MSG, "other1"]})
    assert result.is_error
    assert "hoot login --account work" in str(result.content)
    assert len(rec.requests) == 1


@pytest.mark.anyio
async def test_auth_required_midway_stops_requests() -> None:
    rec = Rec({"lost1": 401})
    result = await _call(rec, {"ids": [MSG, "lost1", "later1"]})
    assert not result.is_error
    codes = [(r["status"], r["error_code"]) for r in result.structured_content["results"]]
    assert codes == [("ok", None), ("error", "auth_required"), ("error", "auth_required")]
    assert len(rec.requests) == 2


# Valid arguments for every tool hoot can register (flags on, scopes granted).
ARGS: dict[str, dict[str, Any]] = {
    "list_folders": {"include_children": True},
    "list_messages": {},
    "get_message": {"id": MSG},
    "search_messages": {"query": "invoice"},
    "list_events": {"start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z"},
    "search_events": {
        "start": "2026-01-01T00:00:00Z",
        "end": "2026-01-02T00:00:00Z",
        "query": "standup",
    },
    "get_event": {"id": MSG},
    "mark_read": {"ids": [MSG], "read": True},
}


@pytest.mark.anyio
async def test_only_non_get_request_is_the_mark_patch() -> None:
    cfg = Config(allow_mail_mark=True, allow_calendar_write=True)
    rec = Rec()
    server = build_server(cfg, MARK, rec.deps(cfg))
    names = await _names(server)
    assert names == set(ARGS), "new tool: add it to ARGS so its requests are scanned"
    async with Client(server) as client:
        for name in sorted(names):
            before = len(rec.requests)
            await client.call_tool(name, ARGS[name])
            assert len(rec.requests) > before, f"{name} sent no request"
    non_get = [r for r in rec.requests if r.method != "GET"]
    assert len(non_get) == 1
    (patch,) = non_get
    assert patch.method == "PATCH"
    assert str(patch.url) == f"{GRAPH_BASE_URL}/me/messages/{MSG.replace('=', '%3D')}"
    assert json.loads(patch.content) == {"isRead": True}
    assert patch.headers["content-type"] == "application/json"
    assert {r.method for r in rec.requests} == {"GET", "PATCH"}


def test_http_client_used_only_in_graph_client_and_no_other_verbs() -> None:
    src = Path(__file__).resolve().parents[2] / "src" / "hoot"
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(src).as_posix()
        if rel != "graph/client.py":
            assert not re.search(r"^\s*(import httpx2|from httpx2)", text, re.M), rel
            assert "._http" not in text, rel
    client = (src / "graph" / "client.py").read_text(encoding="utf-8")
    assert re.findall(r"self\._http\.(\w+)\(", client) == ["aclose", "get", "patch"]
    assert not re.search(r"\.(post|put|delete|request|send|stream)\(", client)
