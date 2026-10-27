"""stdio server: only protocol on stdout; logging setup first."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

import hoot.server as server_mod
from hoot.config import Config
from hoot.graph import GraphClient
from hoot.tools.deps import ToolDeps


def fake_deps() -> ToolDeps:
    async def token() -> str:
        return "test-token"

    import httpx2

    graph = GraphClient(token, "UTC", httpx2.MockTransport(lambda r: httpx2.Response(500)))
    return ToolDeps(graph=graph, config=Config())


def _rpc(id_: int | None, method: str, params: dict[str, Any] | None = None) -> str:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if id_ is not None:
        msg["id"] = id_
    if params is not None:
        msg["params"] = params
    return json.dumps(msg) + "\n"


def test_stdio_subprocess_stdout_is_protocol_only(tmp_path: Path) -> None:
    init = _rpc(
        1,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "0"},
        },
    )
    rest = _rpc(None, "notifications/initialized") + _rpc(2, "tools/list", {})
    env = {k: v for k, v in os.environ.items() if not k.startswith("HOOT_")}
    env["HOOT_LOG_LEVEL"] = "DEBUG"
    errf = (tmp_path / "stderr.log").open("w+")
    proc = subprocess.Popen(
        [sys.executable, "-m", "hoot.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=errf,
        text=True,
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None
    stdout = proc.stdout
    lines: list[str] = []
    both = threading.Event()

    def pump() -> None:  # reader thread; main thread enforces the deadline
        for line in stdout:
            lines.append(line)
            if sum('"id":' in x for x in lines) >= 2:
                both.set()
        both.set()

    reader = threading.Thread(target=pump, daemon=True)
    try:
        reader.start()
        # All requests at once. mcp 2.3.0 cancels in-flight requests on stdin EOF,
        # so EOF is sent only after both responses arrived (or the deadline hit).
        proc.stdin.write(init + rest)
        proc.stdin.flush()
        both.wait(timeout=30)
        proc.stdin.close()
        proc.wait(timeout=30)
        reader.join(timeout=5)
    finally:
        proc.kill()
        errf.close()
    err = (tmp_path / "stderr.log").read_text()
    lines = [line for line in lines if line.strip()]
    messages = [json.loads(line) for line in lines]  # EVERY stdout line is JSON
    assert all(isinstance(m, dict) and m.get("jsonrpc") == "2.0" for m in messages)
    responses = [m for m in messages if "id" in m]
    assert {m["id"] for m in responses} == {1, 2}
    by_id = {m.get("id"): m for m in messages}
    assert by_id[1]["result"]["serverInfo"]["name"] == "hoot"
    # `python -m hoot.server` builds production deps: read tools are listed even signed out.
    names = {t["name"] for t in by_id[2]["result"]["tools"]}
    assert {"list_folders", "list_messages", "get_message", "search_messages"} <= names
    assert proc.returncode == 0, err
    assert f"registered {len(names)} tools" in err  # logs go to stderr


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_run_stdio_sets_up_logging_first(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class FakeServer:
        async def run_stdio_async(self) -> None:
            calls.append("run")

    deps = fake_deps()

    async def aclose() -> None:
        calls.append("aclose")

    monkeypatch.setattr(deps.graph, "aclose", aclose)
    monkeypatch.setattr(server_mod, "setup_logging", lambda level: calls.append(f"log:{level}"))
    monkeypatch.setattr(server_mod, "build_server", lambda *a, **k: FakeServer())
    await server_mod.run_stdio(Config(log_level="INFO"), frozenset(), deps)
    assert calls == ["log:INFO", "run", "aclose"]


@pytest.mark.anyio
async def test_run_stdio_closes_graph_client_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []

    class FailingServer:
        async def run_stdio_async(self) -> None:
            raise RuntimeError("boom")

    deps = fake_deps()

    async def aclose() -> None:
        closed.append(True)

    monkeypatch.setattr(deps.graph, "aclose", aclose)
    monkeypatch.setattr(server_mod, "setup_logging", lambda level: None)
    monkeypatch.setattr(server_mod, "build_server", lambda *a, **k: FailingServer())
    with pytest.raises(RuntimeError):
        await server_mod.run_stdio(Config(), frozenset(), deps)
    assert closed == [True]


def test_build_server_keeps_redaction_on_every_root_handler() -> None:
    import logging

    from hoot.logging import RedactionFilter, setup_logging

    root = logging.getLogger()
    saved = list(root.handlers)
    try:
        for h in saved:
            root.removeHandler(h)
        setup_logging("INFO")
        server_mod.build_server(Config(), frozenset(), fake_deps())
        assert root.handlers
        for h in root.handlers:
            assert any(isinstance(f, RedactionFilter) for f in h.filters), h
        # Also when MCPServer is constructed with no prior handlers (basicConfig path).
        for h in list(root.handlers):
            root.removeHandler(h)
        server_mod.build_server(Config(), frozenset(), fake_deps())
        for h in root.handlers:
            assert any(isinstance(f, RedactionFilter) for f in h.filters), h
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
        for h in saved:
            root.addHandler(h)
