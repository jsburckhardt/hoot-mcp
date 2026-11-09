"""move_messages on Google (#60): gating (AC-1), rejections before any request (AC-2),
per-id statuses, auth loss, deadline, counts-only logging."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import Any

import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_MODIFY, GMAIL_READONLY
from hoot.server import build_server
from hoot.tools.gmail_move import SEND_WARNING, _make_tools

from .fakes import GOOGLE_CONFIG, FakeGoogleClient, google_deps

READ = frozenset({GMAIL_READONLY, CALENDAR_EVENTS_READONLY})
MODIFY = frozenset({GMAIL_MODIFY, CALENDAR_EVENTS_READONLY})
ON = replace(GOOGLE_CONFIG, allow_mail_move=True, mail_move_folders=("ole", "Receipts 2026"))
ID1, ID2, ID3 = "f000000000000001", "f000000000000002", "f000000000000003"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _names(server: MCPServer) -> set[str]:
    return {t.name for t in await server.list_tools()}


@pytest.mark.anyio
async def test_registered_with_flag_modify_and_folders(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        server = build_server(ON, MODIFY, google_deps(config=ON))
    tools = {t.name: t for t in await server.list_tools()}
    assert "move_messages" in tools and "mark_read" not in tools
    schema = tools["move_messages"].input_schema
    assert schema["properties"]["folder"]["enum"] == ["ole", "Receipts 2026"]
    assert SEND_WARNING in caplog.text


@pytest.mark.anyio
async def test_mark_and_move_together() -> None:
    both = replace(ON, allow_mail_mark=True)
    names = await _names(build_server(both, MODIFY, google_deps(config=both)))
    assert {"mark_read", "move_messages"} <= names


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("config", "granted", "log"),
    [
        (GOOGLE_CONFIG, MODIFY, None),  # no flag
        (replace(ON, allow_mail_move=False), MODIFY, None),
        (ON, READ, "hoot login --provider google --account gmail"),  # no gmail.modify
        (replace(ON, mail_move_folders=()), MODIFY, "HOOT_MAIL_MOVE_FOLDERS is empty"),
        (ON, MODIFY | {"https://www.googleapis.com/auth/gmail.send"}, "permissions"),
        (ON, frozenset({GMAIL_MODIFY.upper(), CALENDAR_EVENTS_READONLY}), None),
    ],
)
async def test_not_registered(
    config: Any, granted: frozenset[str], log: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        names = await _names(build_server(config, granted, google_deps(config=config)))
    assert "move_messages" not in names and "list_messages" in names
    assert SEND_WARNING not in caplog.text
    if log is not None:
        assert log in caplog.text


async def _move(client: FakeGoogleClient, ids: list[str], folder: str = "ole", **kw: Any) -> Any:
    (spec,) = _make_tools(client, ON.mail_move_folders, "gmail", **kw)
    return await spec.handler(spec.input_model.model_validate({"ids": ids, "folder": folder}))


@pytest.mark.anyio
async def test_moves_with_resolved_label_and_statuses() -> None:
    client = FakeGoogleClient(
        errors={f"move_message:{ID2}": "not_found", f"move_message:{ID3}": "forbidden"}
    )
    out = await _move(client, [ID1, ID2, ID3], folder="RECEIPTS 2026")
    assert [(r.id, r.status, r.error_code, r.new_id) for r in out.results] == [
        (ID1, "ok", None, ID1),  # Gmail ids do not change
        (ID2, "not_found", None, None),
        (ID3, "error", "forbidden", None),
    ]
    assert out.moved == 1
    assert client.calls[0] == ("resolve_move_label", {"label_name": "Receipts 2026"})
    assert [c[1]["label_id"] for c in client.calls[1:]] == ["Label_Receipts_2026"] * 3


@pytest.mark.anyio
@pytest.mark.parametrize("folder", ["other", "TRASH", "SPAM", "INBOX", "ole/sub", "ol"])
async def test_unconfigured_or_system_folder_rejected_before_any_request(folder: str) -> None:
    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="configured move folders"):
        await _move(client, [ID1], folder=folder)
    assert client.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["F000000000000001", "f00000/../modify", "f000", "x" * 20])
async def test_invalid_or_duplicate_ids_rejected_before_any_request(bad: str) -> None:
    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="Invalid input"):
        await _move(client, [ID1, bad])
    with pytest.raises(ToolError, match="Invalid input"):
        await _move(client, [ID1, ID1])
    assert client.calls == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("code", "match"),
    [
        ("not_found", "not found exactly once among user labels"),
        ("throttled", "label lookup failed \\(throttled\\)"),
        ("auth_required", "hoot login"),
    ],
)
async def test_label_lookup_failures_move_nothing(code: str, match: str) -> None:
    client = FakeGoogleClient(errors={"resolve_move_label": code})
    with pytest.raises(ToolError, match=match):
        await _move(client, [ID1])
    assert [c[0] for c in client.calls] == ["resolve_move_label"]


@pytest.mark.anyio
async def test_auth_lost_first_is_sign_in_error_midway_stops() -> None:
    client = FakeGoogleClient(errors={"move_message": "auth_required"})
    with pytest.raises(ToolError, match="hoot login"):
        await _move(client, [ID1, ID2])
    assert [c[0] for c in client.calls] == ["resolve_move_label", "move_message"]
    client = FakeGoogleClient(errors={f"move_message:{ID2}": "auth_required"})
    out = await _move(client, [ID1, ID2, ID3])
    assert [(r.status, r.error_code) for r in out.results] == [
        ("ok", None),
        ("error", "auth_required"),
        ("error", "auth_required"),
    ]
    assert len(client.calls) == 3


@pytest.mark.anyio
async def test_deadline_marks_leftovers_timeout() -> None:
    class Slow(FakeGoogleClient):
        async def move_message(self, message_id: str, label_id: str) -> None:
            await super().move_message(message_id, label_id)
            if message_id != ID1:
                await asyncio.sleep(1)

    out = await _move(Slow(), [ID1, ID2, ID3], deadline=0.05)
    assert [(r.status, r.error_code) for r in out.results] == [
        ("ok", None),
        ("error", "timeout"),
        ("error", "timeout"),
    ]


@pytest.mark.anyio
async def test_unexpected_exception_is_error_without_text() -> None:
    class Boom(FakeGoogleClient):
        async def move_message(self, message_id: str, label_id: str) -> None:
            raise RuntimeError("secret detail")

    out = await _move(Boom(), [ID1])
    assert (out.results[0].status, out.results[0].error_code) == ("error", "graph_error")


@pytest.mark.anyio
async def test_via_client_counts_only_logging(caplog: pytest.LogCaptureFixture) -> None:
    client = FakeGoogleClient()
    with caplog.at_level(logging.INFO):
        async with Client(build_server(ON, MODIFY, google_deps(client, ON))) as mcp:
            result = await mcp.call_tool("move_messages", {"ids": [ID1, ID2], "folder": "ole"})
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["moved"] == 2
    assert ID1 not in caplog.text and "Label_ole" not in caplog.text
    assert "moved 2 message(s)" in caplog.text
