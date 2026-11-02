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
