import jsonschema  # type: ignore[import-untyped]
import pytest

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
