"""build_server keeps HTTP library logs quiet even without setup_logging (#31)."""

from __future__ import annotations

import logging

import httpx2
import pytest
from mcp.client import Client

from hoot.config import Config
from hoot.graph import GraphClient
from hoot.logging import QUIET_LOGGERS
from hoot.server import build_server
from hoot.tools.deps import ToolDeps

SCOPES = frozenset({"Mail.Read", "Calendars.Read"})


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_build_server_pins_quiet_loggers() -> None:
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.DEBUG)

    async def token() -> str:
        return "t"

    graph = GraphClient(token, "UTC", httpx2.MockTransport(lambda r: httpx2.Response(200)))
    build_server(Config(), SCOPES, ToolDeps(graph=graph, config=Config()))
    for name in QUIET_LOGGERS:
        assert logging.getLogger(name).level == logging.WARNING, name


@pytest.mark.anyio
async def test_tool_call_without_setup_logging_leaks_no_url_or_term(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logging.getLogger("httpx2").setLevel(logging.DEBUG)

    async def token() -> str:
        return "secret-token-value"

    def route(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"value": []})

    graph = GraphClient(token, "UTC", httpx2.MockTransport(route))
    deps = ToolDeps(graph=graph, config=Config())
    caplog.set_level(logging.DEBUG)
    async with Client(build_server(Config(), SCOPES, deps)) as client:
        await client.call_tool("search_messages", {"query": "zzprobeterm", "limit": 1})
    text = caplog.text
    assert "graph.microsoft.com" not in text
    assert "zzprobeterm" not in text
    assert "secret-token-value" not in text
