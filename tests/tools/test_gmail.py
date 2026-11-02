"""Gmail read tools against the frozen GoogleClient interface (FakeGoogleClient)."""

from __future__ import annotations

import base64
import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from hoot.graph import GraphError
from hoot.tools.base import ToolSpec
from hoot.tools.gmail import (
    decode_cursor,
    encode_cursor,
    gmail_tools,
    message_body,
    received_at,
    resolve_label,
)

from .fakes import FakeGoogleClient, google_deps

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "google" / "gmail"
ID1 = "f000000000000001"
ID2 = "f000000000000002"
ID3 = "f000000000000003"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def with_id(msg: dict[str, Any], mid: str) -> dict[str, Any]:
    out = copy.deepcopy(msg)
    out["id"] = mid
    return out


def tools(client: FakeGoogleClient) -> dict[str, ToolSpec[Any, Any]]:
    return {t.name: t for t in gmail_tools(google_deps(client))}


async def call(client: FakeGoogleClient, name: str, **args: Any) -> Any:
    spec = tools(client)[name]
    return await spec.handler(spec.input_model.model_validate(args))


def fields(out: Any) -> dict[str, str | None]:
    return dict(out.content.fields)


def inner(value: str | None) -> str:
    """Text inside the nonce wrapper."""
    assert value is not None
    return value.split(">>", 1)[1].rsplit("<</", 1)[0]


# --- list_folders --------------------------------------------------------------


@pytest.mark.anyio
async def test_list_folders_maps_labels_system_first() -> None:
    labels = load("labels.json")["labels"]
    labels = [labels[2], *labels[:2], labels[3]]  # user label first in the input
    client = FakeGoogleClient(labels=labels, label_details={"INBOX": load("label_inbox.json")})
    out = await call(client, "list_folders", include_children=True)
    assert [f.id for f in out.folders] == ["INBOX", "SENT", "UNREAD", "Label_1"]
    inbox = out.folders[0]
    assert (inbox.unread_count, inbox.total_count, inbox.child_count) == (7, 120, 0)
    assert inbox.parent_id is None and out.truncated is False
    assert inner(fields(out)["3.display_name"]) == "Name 1"
    assert [c[0] for c in client.calls].count("get_label") == 4


@pytest.mark.anyio
async def test_list_folders_caps_at_100_and_drops_bad_ids() -> None:
    labels = [{"id": f"Label_{n}", "name": f"Name {n}", "type": "user"} for n in range(105)]
    labels.append({"id": "bad id/../x", "name": "x", "type": "user"})
    out = await call(FakeGoogleClient(labels=labels), "list_folders")
    assert len(out.folders) == 100 and out.truncated is True
    assert all(f.id.startswith("Label_") for f in out.folders)


@pytest.mark.anyio
async def test_list_folders_skips_label_deleted_meanwhile() -> None:
    labels = [{"id": f"Label_{n}", "name": f"Name {n}", "type": "user"} for n in range(3)]
    client = FakeGoogleClient(labels=labels, errors={"get_label:Label_1": "not_found"})
    out = await call(client, "list_folders")
    assert [f.id for f in out.folders] == ["Label_0", "Label_2"]
    assert inner(fields(out)["1.display_name"]) == "Name 2"


@pytest.mark.anyio
async def test_list_folders_other_label_error_is_raised() -> None:
    labels = [{"id": "Label_0", "name": "x", "type": "user"}]
    client = FakeGoogleClient(labels=labels, errors={"get_label:Label_0": "forbidden"})
    with pytest.raises(ToolError, match="forbidden"):
        await call(client, "list_folders")


# --- list_messages -------------------------------------------------------------


def _client(**kw: Any) -> FakeGoogleClient:
    meta = load("message_metadata.json")
    msgs = {ID1: with_id(meta, ID1), ID2: with_id(load("message_html_only.json"), ID2)}
    return FakeGoogleClient(messages=msgs, **kw)


@pytest.mark.anyio
async def test_list_messages_metadata_mapping() -> None:
    client = _client()
    out = await call(client, "list_messages")
    first, second = out.messages
    assert first.id == ID1 and first.is_read is False and first.has_attachments is None
    assert first.received == received_at(load("message_metadata.json")["internalDate"])
    assert second.is_read is False
    f = fields(out)
    assert inner(f["0.subject"]) == "Subject 1"
    assert inner(f["0.from_name"]) == "Person 1"
    assert inner(f["0.from_address"]) == "user1@example.com"
    assert inner(f["0.preview"]).startswith("Lorem ipsum")
    assert out.next_cursor is None
    name, kwargs = client.calls[0]
    assert name == "list_message_ids"
    assert kwargs == {
        "label_ids": ("INBOX",),
        "q": None,
        "max_results": 20,
        "page_token": None,
        "include_spam_trash": False,
    }
    assert client.calls[1] == ("get_messages_metadata", {"ids": [ID1, ID2], "concurrency": 4})


@pytest.mark.parametrize(
    ("folder", "label"),
    [
        ("inbox", "INBOX"),
        ("INBOX", "INBOX"),
        ("SentItems", "SENT"),
        ("drafts", "DRAFT"),
        ("deleteditems", "TRASH"),
        ("junkemail", "SPAM"),
        ("msgfolderroot", None),
        ("Label_12", "Label_12"),
        ("CATEGORY_UPDATES", "CATEGORY_UPDATES"),
    ],
)
def test_resolve_label(folder: str, label: str | None) -> None:
    assert resolve_label(folder) == label


@pytest.mark.anyio
@pytest.mark.parametrize("folder", ["archive", "Outbox", "scheduled", "bad/label", "a b", "x" * 65])
async def test_unsupported_or_bad_folder_is_invalid_before_any_call(folder: str) -> None:
    client = _client()
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "list_messages", folder=folder)
    assert client.calls == []


@pytest.mark.anyio
async def test_unread_before_and_spam_trash_parameters() -> None:
    client = _client()
    before = datetime(2026, 1, 5, tzinfo=UTC)
    await call(client, "list_messages", folder="junkemail", unread_only=True, before=before)
    kwargs = client.calls[0][1]
    assert kwargs["label_ids"] == ("SPAM", "UNREAD")
    assert kwargs["q"] == f"before:{int(before.timestamp())}"
    assert kwargs["include_spam_trash"] is True


@pytest.mark.anyio
async def test_all_mail_has_no_label() -> None:
    client = _client()
    await call(client, "list_messages", folder="msgfolderroot", unread_only=True)
    assert client.calls[0][1]["label_ids"] == ("UNREAD",)


@pytest.mark.anyio
async def test_cursor_round_trip_and_binding() -> None:
    client = _client(next_token="FAKEpagetoken1")  # noqa: S106 - fake token
    out = await call(client, "list_messages", folder="inbox", limit=2)
    assert out.next_cursor is not None
    client.calls.clear()
    await call(client, "list_messages", folder="INBOX", cursor=out.next_cursor, limit=2)
    assert client.calls[0][1]["page_token"] == "FAKEpagetoken1"  # noqa: S105
    for other in ({"folder": "sentitems"}, {"unread_only": True}):
        client.calls.clear()
        with pytest.raises(ToolError, match="Invalid input"):
            await call(client, "list_messages", cursor=out.next_cursor, **other)
        assert client.calls == []
    with pytest.raises(ToolError, match="Invalid input"):
        await call(
            client, "list_messages", cursor=out.next_cursor, before=datetime(2026, 1, 1, tzinfo=UTC)
        )


@pytest.mark.parametrize(
    "cursor",
    [
        "not-base64!!",
        base64.urlsafe_b64encode(b'{"v":1,"p":"m","t":"FAKE1","h":"x"}').decode(),
        base64.urlsafe_b64encode(b'{"v":2,"p":"g","t":"FAKE1"}').decode(),
        base64.urlsafe_b64encode(b"[1]").decode(),
        "A" * 3000,
    ],
)
def test_malformed_cursor_rejected(cursor: str) -> None:
    with pytest.raises(GraphError):
        decode_cursor(cursor, "INBOX", False)


def test_cursor_token_validated() -> None:
    raw = encode_cursor("FAKEpagetoken1", "INBOX", False)
    assert decode_cursor(raw, "INBOX", False) == "FAKEpagetoken1"
    with pytest.raises(GraphError):
        encode_cursor("bad token/../", "INBOX", False)


@pytest.mark.anyio
async def test_vanished_message_skipped_other_errors_raise() -> None:
    client = _client(list_ids=[ID1, ID3, ID2])
    out = await call(client, "list_messages")
    assert [m.id for m in out.messages] == [ID1, ID2]
    client = _client(errors={f"metadata:{ID2}": "throttled"})
    with pytest.raises(ToolError, match="throttling"):
        await call(client, "list_messages")


@pytest.mark.anyio
async def test_auth_required_names_the_account() -> None:
    client = _client(errors={"list_message_ids": "auth_required"})
    with pytest.raises(ToolError, match="hoot login --account gmail"):
        await call(client, "list_messages")


@pytest.mark.anyio
async def test_malformed_output_id_is_graph_error() -> None:
    bad = with_id(load("message_metadata.json"), "NOT-HEX")
    client = FakeGoogleClient(messages={ID1: bad}, list_ids=[ID1])
    with pytest.raises(ToolError) as err:
        await call(client, "list_messages")
    assert "NOT-HEX" not in str(err.value)


@pytest.mark.anyio
async def test_list_ids_from_client_are_validated() -> None:
    client = FakeGoogleClient(list_ids=["../x"])
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "list_messages")


# --- get_message ---------------------------------------------------------------


@pytest.mark.anyio
async def test_get_message_prefers_plain_text_and_finds_attachment() -> None:
    client = FakeGoogleClient(messages={ID1: load("message_full.json")})
    out = await call(client, "get_message", id=ID1)
    assert client.calls[0] == ("get_message", {"message_id": ID1, "fmt": "full"})
    assert out.id == ID1 and out.is_read is True and out.has_attachments is True
    assert out.body_was_html is False
    f = fields(out)
    assert inner(f["body"]).startswith("Lorem ipsum dolor sit amet")
    assert inner(f["to"]) == "Person 2 <user2@example.com>; user3@example.com"
    assert inner(f["cc"]) == "Person 3 <user4@example.com>"
    assert inner(f["subject"]) == "Subject 1"


@pytest.mark.anyio
async def test_get_message_html_only_is_stripped() -> None:
    client = FakeGoogleClient(messages={ID1: load("message_html_only.json")})
    out = await call(client, "get_message", id=ID1)
    assert out.body_was_html is True and out.has_attachments is False
    body = inner(fields(out)["body"])
    assert "<" not in body and body.startswith("Lorem ipsum")


@pytest.mark.anyio
async def test_injection_stays_inside_one_envelope() -> None:
    client = FakeGoogleClient(messages={ID1: load("message_injection.json")})
    out = await call(client, "get_message", id=ID1)
    values = out.content.fields.values()
    nonce = next(iter(values))[len("<<untrusted:") :][:16]
    for value in values:
        if value:
            assert value.count("<</untrusted:") == 1
            assert value.endswith(f"<</untrusted:{nonce}>>")


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["ZZZZZZZZZZZZZZZZ", "../f000000000000001", "AQMk" + "A" * 40])
async def test_get_message_invalid_id_before_any_call(bad: str) -> None:
    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "get_message", id=bad)
    assert client.calls == []


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("latin-1")).decode().rstrip("=")


def test_mime_walk_charset_rfc2047_and_limits() -> None:
    latin = {
        "mimeType": "text/plain",
        "headers": [{"name": "Content-Type", "value": 'text/plain; charset="ISO-8859-1"'}],
        "body": {"data": _b64("caf\xe9")},
    }
    text, html, att = message_body({"mimeType": "multipart/mixed", "parts": [latin]})
    assert (text, html, att) == ("caf\xe9", False, False)
    unknown = {**latin, "headers": [{"name": "Content-Type", "value": "text/plain; charset=x-no"}]}
    assert message_body(unknown)[0] is not None  # unknown charset -> utf-8 replace
    # attachment-looking text/plain parts are skipped
    att_part = {**latin, "filename": "a.txt", "body": {"attachmentId": "FAKEId1", "data": "eA"}}
    assert message_body({"mimeType": "multipart/mixed", "parts": [att_part]}) == (None, False, True)
    # depth > 10 is not walked
    node: dict[str, Any] = latin
    for _ in range(12):
        node = {"mimeType": "multipart/mixed", "parts": [node]}
    assert message_body(node) == (None, False, False)
    # malformed base64 / non-dict parts do not crash
    assert message_body({"mimeType": "text/plain", "body": {"data": "@@@@"}})[0] is None
    assert message_body({"parts": ["x", None, 3]}) == (None, False, False)


@pytest.mark.parametrize(
    ("raw", "out"),
    [
        ("1767225600000", "2026-01-01T00:00:00Z"),
        ("x", None),
        (1767225600000, None),
        ("9" * 16, None),
    ],
)
def test_received_at(raw: Any, out: str | None) -> None:
    assert received_at(raw) == out


# --- search_messages -------------------------------------------------------------


@pytest.mark.anyio
async def test_search_uses_gmail_query() -> None:
    client = _client()
    out = await call(client, "search_messages", query="from:user1@example.com is:unread", limit=5)
    assert len(out.messages) == 2
    kwargs = client.calls[0][1]
    assert kwargs["q"] == "from:user1@example.com is:unread"
    assert kwargs["label_ids"] == () and kwargs["max_results"] == 5
    assert kwargs["include_spam_trash"] is False


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ['say "hi"', "back\\slash", "ctl\x07"])
async def test_search_rejects_bad_terms_before_any_call(bad: str) -> None:
    client = _client()
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "search_messages", query=bad)
    assert client.calls == []


def test_factory_requires_google_deps() -> None:
    from .fakes import fake_deps

    with pytest.raises(TypeError, match="Google"):
        gmail_tools(fake_deps())
