from dataclasses import replace

import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel

from hoot.config import (
    CAP_CALENDAR_READ,
    CAP_CALENDAR_WRITE,
    CAP_MAIL_MARK,
    CAP_MAIL_MOVE,
    CAP_MAIL_READ,
    Config,
)
from hoot.server import build_server
from hoot.tools import CAPABILITIES, Kind, scope_key
from hoot.tools.calendar import calendar_tools

from .fakes import ALL_CAPS, FAKE_READ, FAKE_WRITE, fake_deps, install

READ = frozenset({"Mail.Read", "Calendars.Read", "offline_access"})
WRITE = READ | {"Calendars.ReadWrite"}
GUID = "00000003-0000-0000-c000-000000000000/"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _names(server: MCPServer) -> set[str]:
    return {t.name for t in await server.list_tools()}


def test_table_shape() -> None:
    assert set(CAPABILITIES) == ALL_CAPS
    assert CAPABILITIES[CAP_CALENDAR_WRITE].kind is Kind.WRITE
    assert CAPABILITIES[CAP_CALENDAR_WRITE].flag == "HOOT_ALLOW_CALENDAR_WRITE"
    assert CAPABILITIES[CAP_MAIL_READ].kind is Kind.READ
    assert CAPABILITIES[CAP_MAIL_READ].flag is None
    assert CAPABILITIES[CAP_MAIL_READ].factories_for("microsoft")  # mail tools (#8)
    # No write tools yet; calendar.read is wired to the calendar factory (#9).
    assert not CAPABILITIES[CAP_CALENDAR_WRITE].factories_for("microsoft")
    assert calendar_tools in CAPABILITIES[CAP_CALENDAR_READ].factories_for("microsoft")
    assert CAPABILITIES[CAP_MAIL_MARK].kind is Kind.WRITE
    assert CAPABILITIES[CAP_MAIL_MARK].flag == "HOOT_ALLOW_MAIL_MARK"
    assert CAPABILITIES[CAP_MAIL_MARK].scopes_for("microsoft") == frozenset({"Mail.ReadWrite"})
    assert CAPABILITIES[CAP_MAIL_MARK].factories_for("microsoft")
    move = CAPABILITIES[CAP_MAIL_MOVE]
    assert move.kind is Kind.WRITE
    assert move.flag == "HOOT_ALLOW_MAIL_MOVE"
    assert move.scopes_for("microsoft") == frozenset({"Mail.ReadWrite"})
    assert move.scopes_for("google") is None  # ADR-20261107-mail-move: Microsoft only
    assert move.factories_for("microsoft") and not move.factories_for("google")
    assert move.list_attr == "mail_move_folders"


def test_table_is_read_only() -> None:
    with pytest.raises(TypeError):
        CAPABILITIES["x"] = CAPABILITIES[CAP_MAIL_READ]  # type: ignore[index]


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("Calendars.ReadWrite", "calendars.readwrite"),
        ("  CALENDARS.READWRITE ", "calendars.readwrite"),
        ("https://graph.microsoft.com/Calendars.ReadWrite", "calendars.readwrite"),
        ("HTTPS://GRAPH.MICROSOFT.COM/Mail.Read", "mail.read"),
        (GUID + "Mail.Read", "mail.read"),
        (GUID.upper() + "Mail.Read", "mail.read"),
    ],
)
def test_scope_key(raw: str, key: str) -> None:
    assert scope_key(raw) == key


@pytest.mark.anyio
async def test_v1_real_table_registers_only_read_tools() -> None:
    names = await _names(build_server(Config(allow_calendar_write=True), WRITE, fake_deps()))
    assert {"list_folders", "list_messages", "get_message", "search_messages"} <= names
    assert not any("create" in n or "update" in n or "delete" in n for n in names)


def test_real_factories_reject_missing_deps() -> None:
    with pytest.raises(TypeError, match="ToolDeps"):
        build_server(Config(), READ, None)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("flag", "granted", "present"),
    [
        (False, WRITE, False),  # flag off
        (True, READ, False),  # scope missing
        (True, WRITE | {"Mail.Send"}, False),  # over-scoped consent
        (True, WRITE, True),  # flag + scope
        (True, WRITE | {"openid", "profile", "email"}, True),  # MSAL OIDC scopes ignored
        (True, frozenset({"calendars.readwrite"}), True),  # case-insensitive
        (True, frozenset({"CALENDARS.READWRITE"}), True),  # upper-case
        (True, frozenset({"https://graph.microsoft.com/Calendars.ReadWrite"}), True),
        (True, frozenset({GUID + "Calendars.ReadWrite"}), True),
        (True, frozenset({"HTTPS://GRAPH.MICROSOFT.COM/MAIL.SEND"}), False),  # over-scope
        (True, frozenset(), False),  # logged out
    ],
)
async def test_write_gating(
    monkeypatch: pytest.MonkeyPatch, flag: bool, granted: frozenset[str], present: bool
) -> None:
    install(monkeypatch)
    names = await _names(build_server(Config(allow_calendar_write=flag), granted, fake_deps()))
    assert "fake_read" in names  # reads always registered
    assert ("fake_create_event" in names) is present


@pytest.mark.anyio
async def test_v1_enabled_capabilities_keep_write_inert(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, enabled=None)
    names = await _names(build_server(Config(allow_calendar_write=True), WRITE, fake_deps()))
    assert names == {"fake_read"}


@pytest.mark.anyio
async def test_write_scope_counts_as_over_scoped_when_not_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(monkeypatch, enabled=ALL_CAPS - {CAP_CALENDAR_WRITE})
    names = await _names(build_server(Config(allow_calendar_write=True), WRITE, fake_deps()))
    assert names == {"fake_read"}


class _NoEnvOut(BaseModel):
    text: str


class _LooseIn(BaseModel):
    text: str


@pytest.mark.parametrize(
    ("reads", "writes", "match"),
    [
        ([replace(FAKE_READ, kind=Kind.WRITE)], [], "kind"),
        ([], [replace(FAKE_WRITE, kind=Kind.READ)], "kind"),
        ([replace(FAKE_READ, output_model=_NoEnvOut)], [], "Envelope"),  # type: ignore[arg-type]
        ([replace(FAKE_READ, input_model=_LooseIn)], [], "forbid"),  # type: ignore[arg-type]
        ([replace(FAKE_READ, capability=CAP_CALENDAR_WRITE)], [], "wrong capability"),
        ([FAKE_READ, FAKE_READ], [], "duplicate"),
        ([], [replace(FAKE_WRITE, annotations=None)], "read_only_hint"),
    ],
)
def test_build_rejects_bad_specs(
    monkeypatch: pytest.MonkeyPatch, reads: list[object], writes: list[object], match: str
) -> None:
    install(monkeypatch, reads=reads, writes=writes)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=match):
        build_server(Config(allow_calendar_write=True), WRITE, fake_deps())


def test_registration_locked_after_build() -> None:
    server = build_server(Config(), READ, fake_deps())

    async def late() -> None:
        return None

    with pytest.raises(RuntimeError, match="closed"):
        server.add_tool(late, name="late")


@pytest.mark.anyio
async def test_call_via_client_uses_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    async with Client(build_server(Config(), READ, fake_deps())) as client:
        result = await client.call_tool("fake_read", {"text": "hi"})
    assert not result.is_error
    content = result.structured_content["content"]
    assert content["untrusted"] is True
    assert "hi" in content["fields"]["subject"]


@pytest.mark.anyio
async def test_unknown_argument_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch)
    async with Client(build_server(Config(), READ, fake_deps())) as client:
        result = await client.call_tool("fake_read", {"text": "hi", "unknown_key": 1})
    assert result.is_error
