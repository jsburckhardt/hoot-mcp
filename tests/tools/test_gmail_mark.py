"""mark_read on Google: gating (flag + gmail.modify), exact verb, statuses (AC-10)."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer

from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_MODIFY, GMAIL_READONLY
from hoot.server import build_server
from hoot.tools.gmail_mark import SEND_WARNING, _make_tools

from .fakes import GOOGLE_CONFIG, FakeGoogleClient, google_deps

READ = frozenset({GMAIL_READONLY, CALENDAR_EVENTS_READONLY})
MARK = frozenset({GMAIL_MODIFY, CALENDAR_EVENTS_READONLY})
ON = replace(GOOGLE_CONFIG, allow_mail_mark=True)
ID1, ID2, ID3 = "f000000000000001", "f000000000000002", "f000000000000003"
READ_TOOLS = {"list_folders", "list_messages", "get_message", "search_messages"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _names(server: MCPServer) -> set[str]:
    return {t.name for t in await server.list_tools()}


@pytest.mark.anyio
async def test_absent_without_flag() -> None:
    names = await _names(build_server(GOOGLE_CONFIG, MARK, google_deps()))
    assert "mark_read" not in names and names >= READ_TOOLS


@pytest.mark.anyio
async def test_absent_with_flag_but_readonly_grant_warns(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        names = await _names(build_server(ON, READ, google_deps(config=ON)))
    assert "mark_read" not in names and names >= READ_TOOLS
    assert "hoot login --provider google --account gmail" in caplog.text
    assert SEND_WARNING not in caplog.text


@pytest.mark.anyio
async def test_present_with_flag_and_modify_and_loud_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        server = build_server(ON, MARK, google_deps(config=ON))
    tools = {t.name: t for t in await server.list_tools()}
    assert "mark_read" in tools and set(tools) >= READ_TOOLS
    ann = tools["mark_read"].annotations
    assert ann is not None and ann.read_only_hint is False
    assert SEND_WARNING in caplog.text and "SEND" in SEND_WARNING


@pytest.mark.anyio
@pytest.mark.parametrize(
    "granted",
    [
        MARK | {"https://www.googleapis.com/auth/gmail.send"},
        MARK | {"https://mail.google.com/"},
        MARK | {"https://www.googleapis.com/auth/calendar"},
        MARK | {"Mail.ReadWrite"},  # a Microsoft scope is not a Google scope
    ],
)
async def test_absent_when_over_scoped(
    granted: frozenset[str], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        names = await _names(build_server(ON, granted, google_deps(config=ON)))
    assert "mark_read" not in names
    assert "myaccount.google.com/permissions" in caplog.text


@pytest.mark.anyio
async def test_google_scopes_compared_exactly() -> None:
    upper = frozenset({GMAIL_MODIFY.upper(), CALENDAR_EVENTS_READONLY})
    names = await _names(build_server(ON, upper, google_deps(config=ON)))
    assert "mark_read" not in names


async def _mark(client: FakeGoogleClient, ids: list[str], read: bool = True, **kw: Any) -> Any:
    (spec,) = _make_tools(client, "gmail", **kw)
    return await spec.handler(spec.input_model.model_validate({"ids": ids, "read": read}))


@pytest.mark.anyio
@pytest.mark.parametrize("read", [True, False])
async def test_mark_read_sets_unread_label_and_statuses(read: bool) -> None:
    client = FakeGoogleClient(
        errors={f"set_message_unread:{ID2}": "not_found", f"set_message_unread:{ID3}": "forbidden"}
    )
    out = await _mark(client, [ID1, ID2, ID3], read)
    assert [(r.id, r.status, r.error_code) for r in out.results] == [
        (ID1, "ok", None),
        (ID2, "not_found", None),
        (ID3, "error", "forbidden"),
    ]
    assert out.updated == 1
    assert [c[1] for c in client.calls] == [
        {"message_id": i, "unread": not read} for i in (ID1, ID2, ID3)
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "bad",
    [
        "FAKEId000000000000000000021=",  # Graph-shaped id
        "F000000000000001",  # upper-case hex
        "f00000/../modify",
        "f000",
        "f" * 33,
    ],
)
async def test_invalid_ids_rejected_before_any_request(bad: str) -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="Invalid input"):
        await _mark(client, [ID1, bad])
    assert client.calls == []


@pytest.mark.anyio
async def test_auth_lost_first_is_sign_in_error_midway_stops() -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    client = FakeGoogleClient(errors={"set_message_unread": "auth_required"})
    with pytest.raises(ToolError, match="hoot login --account gmail"):
        await _mark(client, [ID1, ID2])
    assert len(client.calls) == 1
    client = FakeGoogleClient(errors={f"set_message_unread:{ID2}": "auth_required"})
    out = await _mark(client, [ID1, ID2, ID3])
    assert [(r.status, r.error_code) for r in out.results] == [
        ("ok", None),
        ("error", "auth_required"),
        ("error", "auth_required"),
    ]
    assert len(client.calls) == 2


@pytest.mark.anyio
async def test_deadline_marks_leftovers_timeout() -> None:
    import asyncio

    class Slow(FakeGoogleClient):
        async def set_message_unread(self, message_id: str, unread: bool) -> None:
            await super().set_message_unread(message_id, unread)
            if message_id != ID1:
                await asyncio.sleep(1)

    client = Slow()
    out = await _mark(client, [ID1, ID2, ID3], deadline=0.05)
    assert [(r.status, r.error_code) for r in out.results] == [
        ("ok", None),
        ("error", "timeout"),
        ("error", "timeout"),
    ]


@pytest.mark.anyio
async def test_via_client_returns_no_content(caplog: pytest.LogCaptureFixture) -> None:
    client = FakeGoogleClient()
    with caplog.at_level(logging.INFO):
        async with Client(build_server(ON, MARK, google_deps(client, ON))) as mcp:
            result = await mcp.call_tool("mark_read", {"ids": [ID1, ID2]})
    assert not result.is_error
    assert result.structured_content["updated"] == 2
    assert "content" not in result.structured_content
    assert ID1 not in caplog.text  # count only, never ids
