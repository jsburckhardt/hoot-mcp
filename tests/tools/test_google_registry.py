"""Provider selection: a Google server registers only Google tools (ToolDeps.google)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from mcp.server.mcpserver import MCPServer

import hoot.auth as auth_mod
from hoot.config import (
    CALENDAR_EVENTS_READONLY,
    CAP_CALENDAR_READ,
    CAP_CALENDAR_WRITE,
    CAP_MAIL_MARK,
    CAP_MAIL_READ,
    GMAIL_MODIFY,
    GMAIL_READONLY,
    PROVIDER_GOOGLE,
    Config,
)
from hoot.google import GoogleClient
from hoot.server import build_server
from hoot.tools import CAPABILITIES, scope_key
from hoot.tools.calendar import calendar_tools
from hoot.tools.deps import ToolDeps, make_deps
from hoot.tools.gcal import gcal_tools
from hoot.tools.gmail import gmail_tools
from hoot.tools.gmail_mark import gmail_mark_tools
from hoot.tools.mail import mail_tools

from .fakes import GOOGLE_CONFIG, FakeGoogleClient, fake_deps, google_deps

READ = frozenset({GMAIL_READONLY, CALENDAR_EVENTS_READONLY})
ALL = {
    "list_folders",
    "list_messages",
    "get_message",
    "search_messages",
    "list_events",
    "get_event",
    "search_events",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _names(server: MCPServer) -> set[str]:
    return {t.name for t in await server.list_tools()}


def test_table_has_google_factories_and_scopes() -> None:
    assert CAPABILITIES[CAP_MAIL_READ].factories_for(PROVIDER_GOOGLE) == (gmail_tools,)
    assert CAPABILITIES[CAP_CALENDAR_READ].factories_for(PROVIDER_GOOGLE) == (gcal_tools,)
    assert CAPABILITIES[CAP_MAIL_MARK].factories_for(PROVIDER_GOOGLE) == (gmail_mark_tools,)
    assert CAPABILITIES[CAP_MAIL_READ].factories_for("microsoft") == (mail_tools,)
    assert calendar_tools not in CAPABILITIES[CAP_CALENDAR_READ].factories_for(PROVIDER_GOOGLE)
    assert CAPABILITIES[CAP_MAIL_MARK].scopes_for(PROVIDER_GOOGLE) == frozenset({GMAIL_MODIFY})
    assert CAPABILITIES[CAP_MAIL_READ].scopes_for(PROVIDER_GOOGLE) == frozenset({GMAIL_READONLY})
    assert CAPABILITIES[CAP_CALENDAR_READ].scopes_for(PROVIDER_GOOGLE) == frozenset(
        {CALENDAR_EVENTS_READONLY}
    )
    assert CAPABILITIES[CAP_CALENDAR_WRITE].scopes_for(PROVIDER_GOOGLE) is None
    assert CAPABILITIES[CAP_MAIL_READ].factories_for("other") == ()


def test_scope_key_google_is_exact() -> None:
    assert scope_key(f" {GMAIL_MODIFY} ", PROVIDER_GOOGLE) == GMAIL_MODIFY
    assert scope_key(GMAIL_MODIFY.upper(), PROVIDER_GOOGLE) == GMAIL_MODIFY.upper()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "granted", [READ, frozenset({GMAIL_MODIFY, CALENDAR_EVENTS_READONLY}), frozenset()]
)
async def test_google_server_registers_same_read_tool_names(granted: frozenset[str]) -> None:
    assert await _names(build_server(GOOGLE_CONFIG, granted, google_deps())) == ALL


@pytest.mark.anyio
async def test_microsoft_and_google_publish_compatible_schemas() -> None:
    """Mail schemas are identical. Google calendar schemas (#55) are a strict superset:
    one optional ``calendar`` input, plus ``calendar`` per event and ``calendar_errors``."""
    ms = {t.name: t for t in await build_server(Config(), frozenset(), fake_deps()).list_tools()}
    gg = {t.name: t for t in await build_server(GOOGLE_CONFIG, READ, google_deps()).list_tools()}
    assert set(ms) == set(gg) == ALL
    calendar = {"list_events", "get_event", "search_events"}
    for name in ALL - calendar:
        assert ms[name].input_schema == gg[name].input_schema, name
        assert ms[name].output_schema == gg[name].output_schema, name
    for name in calendar:
        g_in = dict(gg[name].input_schema)
        g_props = dict(g_in["properties"])
        assert "calendar" not in g_in.get("required", [])
        del g_props["calendar"]
        assert {**g_in, "properties": g_props} == ms[name].input_schema, name
        m_out, g_out = ms[name].output_schema, gg[name].output_schema
        assert m_out is not None and g_out is not None
        assert set(m_out["properties"]) < set(g_out["properties"]), name
        assert set(m_out.get("required", [])) <= set(g_out.get("required", [])), name


@pytest.mark.anyio
async def test_calendar_write_flag_inert_on_google() -> None:
    cfg = replace(GOOGLE_CONFIG, allow_calendar_write=True)
    assert await _names(build_server(cfg, READ, google_deps(config=cfg))) == ALL


def test_google_server_with_graph_deps_is_a_wiring_error() -> None:
    with pytest.raises(TypeError, match="Google"):
        build_server(GOOGLE_CONFIG, READ, fake_deps(GOOGLE_CONFIG))


def test_microsoft_server_with_google_deps_is_a_wiring_error() -> None:
    with pytest.raises(TypeError, match="Microsoft"):
        build_server(Config(), frozenset(), google_deps(config=Config()))


@pytest.mark.anyio
async def test_make_deps_builds_exactly_one_client(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    async def fake_token(config: Config) -> str:
        calls.append(config)
        return "test-token"

    monkeypatch.setattr(auth_mod, "get_access_token", fake_token)
    google = make_deps(GOOGLE_CONFIG)
    assert google.graph is None and isinstance(google.google, GoogleClient)
    ms = make_deps(Config())
    assert ms.google is None and ms.graph is not None
    await google.aclose()
    await ms.aclose()


@pytest.mark.anyio
async def test_aclose_closes_google_client() -> None:
    client = FakeGoogleClient()
    await ToolDeps(graph=None, config=GOOGLE_CONFIG, google=client).aclose()
    assert client.closed is True
