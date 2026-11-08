"""mark_read tool, gating and the only-write guarantee (ADR-20261029-mail-mark)."""

from __future__ import annotations

import ast
import asyncio
import json
import logging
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
async def test_absent_when_over_scoped_warns(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="hoot")
    names = await _names(build_server(ON, MARK | {"Mail.Send"}, Rec().deps(ON)))
    assert "mark_read" not in names
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "HOOT_ALLOW_MAIL_MARK" in warnings[0] and "exceed" in warnings[0]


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
@pytest.mark.parametrize("bad", ["../x", "a b", "a?b", "a/b", "?", "#", "%2F", "..", "x" * 513, ""])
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
    assert str(patch.url) == f"{GRAPH_BASE_URL}/me/messages/{MSG}"
    assert json.loads(patch.content) == {"isRead": True}
    assert patch.headers["content-type"] == "application/json"
    assert {r.method for r in rec.requests} == {"GET", "PATCH"}


@pytest.mark.anyio
async def test_logs_count_of_changed_ids_only(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="hoot")
    await _call(Rec({"missing1": 404}), {"ids": [MSG, "missing1"]})
    info = [r.getMessage() for r in caplog.records if "mark_read changed" in r.getMessage()]
    assert info == ["mark_read changed 1 message(s)"]
    assert not any(MSG in r.getMessage() for r in caplog.records)


@pytest.mark.anyio
async def test_overall_deadline_marks_leftovers_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import hoot.tools.mail_mark as mm

    monkeypatch.setattr(mm, "MARK_DEADLINE_S", 0.2)
    calls: list[str] = []

    async def slow(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.path)
        if len(calls) > 1:
            await asyncio.sleep(5)
        return httpx2.Response(200, json={})

    async def token() -> str:
        return "test-token"

    graph = GraphClient(token, "UTC", httpx2.MockTransport(slow))
    server = build_server(ON, MARK, ToolDeps(graph=graph, config=ON))
    async with Client(server) as client:
        result = await client.call_tool("mark_read", {"ids": [MSG, "slow1", "later1"]})
    assert not result.is_error
    codes = [(r["status"], r["error_code"]) for r in result.structured_content["results"]]
    assert codes == [("ok", None), ("error", "timeout"), ("error", "timeout")]
    assert result.structured_content["updated"] == 1
    assert len(calls) == 2  # nothing sent after the deadline


# --- static (AST) checks: HTTP client only in the guarded client modules ----------

SRC = Path(__file__).resolve().parents[2] / "src" / "hoot"
FORBIDDEN_MODULES = (
    "urllib.request",
    "urllib3",
    "http.client",
    "requests",
    "aiohttp",
    "httpx",
    "socket",
    "ssl",
    "importlib",
)
ALLOWED_IMPORTS = {"importlib.metadata"}  # hoot/__init__.py: package version only
HTTP_NAMES = {"httpx2", "_http", "GraphClient", "graph", "GoogleClient", "google"}
#: Modules allowed to import/use the HTTP client (CC-graph-client, CC-google-client,
#: CC-google-auth): the two guarded API clients and the OAuth token/revoke client.
HTTP_MODULES = {"graph/client.py", "graph/limits.py", "google/client.py", "google/oauth.py"}


def _modules(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        return [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return []


def _names_in(node: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.add(n.value)
    return out


def _trees() -> dict[str, ast.Module]:
    return {
        p.relative_to(SRC).as_posix(): ast.parse(p.read_text(encoding="utf-8"))
        for p in sorted(SRC.rglob("*.py"))
    }


def test_ast_no_other_http_stacks_or_dynamic_imports() -> None:
    for rel, tree in _trees().items():
        for node in ast.walk(tree):
            for mod in _modules(node):
                if mod in ALLOWED_IMPORTS or (
                    isinstance(node, ast.ImportFrom) and node.module in ALLOWED_IMPORTS
                ):
                    continue
                for bad in FORBIDDEN_MODULES:
                    assert mod != bad and not mod.startswith(bad + "."), (rel, mod)
                if mod == "httpx2" or mod.startswith("httpx2."):
                    assert rel in HTTP_MODULES, (rel, mod)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"__import__", "eval", "exec"}, rel
                if node.func.id in {"getattr", "setattr"}:
                    assert rel not in HTTP_MODULES, rel
                    assert not (_names_in(node) & HTTP_NAMES), (rel, ast.unparse(node))
            if isinstance(node, ast.Attribute) and node.attr == "_http":
                assert rel in HTTP_MODULES, rel


def test_ast_http_client_calls_only_get_patch_and_one_post() -> None:
    tree = _trees()["graph/client.py"]
    calls = [
        n.func.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Attribute)
        and n.func.value.attr == "_http"
    ]
    assert sorted(calls) == ["aclose", "get", "patch", "post"]
    # The one post is the move (ADR-20261107-mail-move), only inside _send_move.
    (send_move,) = [
        n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_send_move"
    ]
    assert any(isinstance(n, ast.Attribute) and n.attr == "post" for n in ast.walk(send_move)), (
        "post must be issued from _send_move"
    )
    posts = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "post"]
    assert len(posts) == 1
    verbs = {"put", "delete", "request", "send", "stream", "build_request"}
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not attrs & verbs, attrs & verbs


def test_ast_google_client_calls_only_get_and_post() -> None:
    """CC-google-client: ``self._http`` only get/post/aclose; no other verb anywhere."""
    trees = _trees()
    if "google/client.py" not in trees:
        pytest.skip("google/client.py not on this branch yet (agent B, merged by the lead)")
    tree = trees["google/client.py"]
    calls = {
        n.func.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Attribute)
        and n.func.value.attr == "_http"
    }
    assert calls <= {"get", "post", "aclose"} and "post" in calls, calls
    verbs = {"patch", "put", "delete", "request", "send", "stream", "build_request"}
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not attrs & verbs, attrs & verbs


def test_ast_tools_never_touch_http() -> None:
    """Google tools reach the network only through GoogleClient's typed methods."""
    for rel in ("tools/gmail.py", "tools/gmail_mark.py", "tools/gcal.py"):
        tree = _trees()[rel]
        assert not any(
            isinstance(n, ast.Attribute) and n.attr in {"_http", "post", "patch"}
            for n in ast.walk(tree)
        ), rel
