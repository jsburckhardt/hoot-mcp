import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped]
import pytest
from mcp.client import Client

from hoot.config import Config
from hoot.server import build_server

from .fakes import FIXTURES, fake_deps, install

GRANTED = frozenset({"Mail.Read", "Calendars.Read", "Calendars.ReadWrite", "offline_access"})


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _resolve(schema: dict, root: dict) -> dict:  # type: ignore[type-arg]
    ref = schema.get("$ref")
    if ref is None:
        return schema
    node = root
    for part in ref.removeprefix("#/").split("/"):
        node = node[part]
    return node


@pytest.mark.anyio
async def test_every_tool_has_schemas_and_fixtures_validate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(monkeypatch)
    server = build_server(Config(allow_calendar_write=True), GRANTED, fake_deps())
    tools = await server.list_tools()
    assert {t.name for t in tools} == set(FIXTURES)
    for tool in tools:
        assert tool.description
        assert tool.input_schema["type"] == "object"
        assert tool.input_schema.get("additionalProperties") is False
        assert tool.output_schema is not None and tool.output_schema["type"] == "object"
        good_in, good_out = FIXTURES[tool.name]
        jsonschema.validate(good_in, tool.input_schema)
        jsonschema.validate(good_out, tool.output_schema)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({**good_in, "unknown_key": 1}, tool.input_schema)


@pytest.mark.anyio
async def test_content_tool_envelope_schema_requires_untrusted_and_notice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install(monkeypatch)
    server = build_server(Config(), GRANTED, fake_deps())
    (tool,) = [t for t in await server.list_tools() if t.name == "fake_read"]
    out = tool.output_schema
    assert out is not None
    env = _resolve(out["properties"]["content"], out)
    assert {"untrusted", "notice"} <= set(env["required"])
    bad = {"content": {"untrusted": False, "notice": "n", "fields": {}}}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, out)


@pytest.mark.anyio
async def test_mark_read_schema_contract() -> None:
    cfg = Config(allow_mail_mark=True)
    granted = frozenset({"Mail.ReadWrite", "Calendars.Read", "offline_access"})
    tools = {t.name: t for t in await build_server(cfg, granted, fake_deps(cfg)).list_tools()}
    tool = tools["mark_read"]
    ins, out = tool.input_schema, tool.output_schema
    assert out is not None
    assert ins.get("additionalProperties") is False
    assert set(ins["properties"]) == {"ids", "read"}
    assert ins["required"] == ["ids"]
    ids = ins["properties"]["ids"]
    assert ids["type"] == "array"
    assert ids["items"] == {"type": "string"}
    assert (ids["minItems"], ids["maxItems"], ids["uniqueItems"]) == (1, 50, True)
    assert ins["properties"]["read"]["default"] is True
    jsonschema.validate({"ids": ["a"], "read": False}, ins)
    bad_inputs: list[dict[str, list[str]]] = [
        {"ids": []},
        {"ids": ["a", "a"]},
        {"ids": [f"i{n}" for n in range(51)]},
    ]
    for bad_in in bad_inputs:
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad_in, ins)
    # The id charset is enforced by the handler (tests/tools/test_mail_mark.py).
    good = {"results": [{"id": "a", "status": "not_found", "error_code": None}], "updated": 0}
    jsonschema.validate(good, out)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"results": [{"id": "a", "status": "deleted"}], "updated": 0}, out)
    assert "content" not in out["properties"]  # never message content


@pytest.mark.anyio
async def test_move_messages_schema_contract() -> None:
    cfg = Config(allow_mail_move=True, mail_move_folders=("ole",))
    granted = frozenset({"Mail.ReadWrite", "Calendars.Read", "offline_access"})
    tools = {t.name: t for t in await build_server(cfg, granted, fake_deps(cfg)).list_tools()}
    tool = tools["move_messages"]
    ins, out = tool.input_schema, tool.output_schema
    assert out is not None
    assert ins.get("additionalProperties") is False
    assert set(ins["properties"]) == {"ids", "folder"}
    assert sorted(ins["required"]) == ["folder", "ids"]
    ids = ins["properties"]["ids"]
    assert (ids["minItems"], ids["maxItems"], ids["uniqueItems"]) == (1, 50, True)
    # B1: the owner allowlist is published as an enum (matching stays case-insensitive).
    folder = ins["properties"]["folder"]
    assert folder["enum"] == ["ole"]
    assert (folder["type"], folder["minLength"], folder["maxLength"]) == ("string", 1, 64)
    many = Config(allow_mail_move=True, mail_move_folders=("ole", "Receipts 2026"))
    tools2 = {t.name: t for t in await build_server(many, granted, fake_deps(many)).list_tools()}
    assert tools2["move_messages"].input_schema["properties"]["folder"]["enum"] == [
        "ole",
        "Receipts 2026",
    ]
    good = {
        "results": [{"id": "a", "status": "ok", "error_code": None, "new_id": "b"}],
        "moved": 1,
    }
    jsonschema.validate(good, out)
    assert set(out["properties"]) == {"results", "moved"}  # never message content


# --- Google tools (AC-9): same names/schemas; real outputs validate ---------------

GOOGLE_FIX = Path(__file__).resolve().parents[1] / "fixtures" / "google"


def _gload(name: str) -> Any:
    return json.loads((GOOGLE_FIX / name).read_text(encoding="utf-8"))


@pytest.mark.anyio
async def test_google_tool_outputs_validate_against_published_schemas() -> None:
    from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_MODIFY

    from .fakes import GOOGLE_CONFIG, FakeGoogleClient, google_deps

    cfg = replace(GOOGLE_CONFIG, allow_mail_mark=True)
    mid = "f000000000000001"
    client = FakeGoogleClient(
        labels=_gload("gmail/labels.json")["labels"],
        label_details={"INBOX": _gload("gmail/label_inbox.json")},
        messages={mid: _gload("gmail/message_full.json")},
        next_token="FAKEpagetoken1",  # noqa: S106 - fake page token
        events=_gload("calendar/events_page.json")["items"],
    )
    rng = {"start": "2026-02-09T00:00:00Z", "end": "2026-02-16T00:00:00Z"}
    calls: dict[str, dict[str, Any]] = {
        "list_folders": {},
        "list_messages": {"limit": 1},
        "get_message": {"id": mid},
        "search_messages": {"query": "is:unread"},
        "list_events": rng,
        "get_event": {"id": "fakeevent1"},
        "search_events": {**rng, "query": "sync"},
        "mark_read": {"ids": [mid]},
    }
    server = build_server(
        cfg, frozenset({GMAIL_MODIFY, CALENDAR_EVENTS_READONLY}), google_deps(client, cfg)
    )
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == set(calls)
    async with Client(server) as mcp:
        for name, args in calls.items():
            jsonschema.validate(args, tools[name].input_schema)
            result = await mcp.call_tool(name, args)
            assert not result.is_error, name
            jsonschema.validate(result.structured_content, tools[name].output_schema)
