"""Gmail label move (#60): guard shape, label resolution, client request (AC-2/AC-3)."""

from __future__ import annotations

from typing import Any

import httpx2
import pytest

from hoot.google.client import (
    GMAIL_BASE_URL,
    MARK_READ_BODY,
    WriteGuardError,
    check_google_request,
    move_body,
)
from hoot.graph import GraphError

from .conftest import Recorder, run

G = "https://gmail.googleapis.com/gmail/v1/users/me"
MOD = f"{G}/messages/0123abcd/modify"
OK = frozenset({"Label_7"})
LABELS: dict[str, Any] = {
    "labels": [
        {"id": "INBOX", "name": "INBOX", "type": "system"},
        {"id": "TRASH", "name": "TRASH", "type": "system"},
        {"id": "SPAM", "name": "ole", "type": "system"},  # a system label never matches
        {"id": "Label_7", "name": "Ole", "type": "user"},
        {"id": "Label_8", "name": "Receipts", "type": "user"},
        {"id": "Label_9", "name": "receipts", "type": "user"},
        {"id": "Label_10", "name": "ole/sub", "type": "user"},
    ]
}


def test_guard_allows_exact_move_body() -> None:
    body = b'{"addLabelIds":["Label_7"],"removeLabelIds":["INBOX"]}'
    assert move_body("Label_7") == body
    check_google_request("POST", MOD, body, move_labels=OK)
    check_google_request("POST", MOD, MARK_READ_BODY, move_labels=OK)  # mark unchanged


@pytest.mark.parametrize(
    "body",
    [
        b'{"addLabelIds":["Label_8"],"removeLabelIds":["INBOX"]}',  # not resolved
        b'{"addLabelIds":["TRASH"],"removeLabelIds":["INBOX"]}',
        b'{"addLabelIds":["SPAM"],"removeLabelIds":["INBOX"]}',
        b'{"addLabelIds":["INBOX"],"removeLabelIds":["INBOX"]}',
        b'{"addLabelIds":["CATEGORY_SOCIAL"],"removeLabelIds":["INBOX"]}',
        b'{"addLabelIds":["Label_7"],"removeLabelIds":["UNREAD"]}',
        b'{"addLabelIds":["Label_7"],"removeLabelIds":["INBOX","UNREAD"]}',
        b'{"addLabelIds":["Label_7"],"removeLabelIds":[]}',
        b'{"addLabelIds":["Label_7"]}',
        b'{"addLabelIds":["Label_7","TRASH"],"removeLabelIds":["INBOX"]}',
        b'{"addLabelIds":["Label_7"],"removeLabelIds":["INBOX"],"x":1}',
        b'{"removeLabelIds":["INBOX"],"addLabelIds":["Label_7"]}',  # key order
        b'{"addLabelIds": ["Label_7"], "removeLabelIds": ["INBOX"]}',  # whitespace
        b'{"addLabelIds":["Label_7"],"removeLabelIds":["INBOX"]}\n',
        b'{"addLabelIds":["label_7"],"removeLabelIds":["INBOX"]}',
        b'{"removeLabelIds":["INBOX"]}',
    ],
)
def test_guard_rejects_move_variants(body: bytes) -> None:
    with pytest.raises(WriteGuardError):
        check_google_request("POST", MOD, body, move_labels=OK)


def test_guard_rejects_system_id_even_if_allowlisted() -> None:
    for label in ("TRASH", "SPAM", "INBOX", "CATEGORY_PROMOTIONS"):
        with pytest.raises(WriteGuardError):
            check_google_request("POST", MOD, move_body(label), move_labels=frozenset({label}))


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("POST", f"{MOD}?x=1"),
        ("POST", f"{MOD}#x"),
        ("POST", f"{G}/messages/0123abcd/trash"),
        ("POST", f"{G}/messages/batchModify"),
        ("POST", f"{G}/threads/0123abcd/modify"),
        ("PUT", MOD),
        ("PATCH", MOD),
        ("GET", MOD),
    ],
)
def test_guard_rejects_move_body_elsewhere(method: str, url: str) -> None:
    with pytest.raises(WriteGuardError):
        check_google_request(method, url, move_body("Label_7"), move_labels=OK)


def test_guard_without_resolution_rejects_move() -> None:
    with pytest.raises(WriteGuardError):
        check_google_request("POST", MOD, move_body("Label_7"))


def _labels(_: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, json=LABELS)


def test_resolve_and_move_sends_exact_request() -> None:
    rec = Recorder(_labels, httpx2.Response(200, json={"id": "0123abcd", "snippet": "secret"}))

    async def go() -> str:
        async with rec.client(move_label_names=("ole", "Receipts")) as c:
            label = await c.resolve_move_label("OLE")  # configured, case-insensitive
            await c.move_message("0123abcd", label)
            return label

    assert run(go()) == "Label_7"
    get, post = rec.requests
    assert get.method == "GET" and str(get.url) == f"{GMAIL_BASE_URL}/labels"
    assert post.method == "POST"
    assert str(post.url) == f"{GMAIL_BASE_URL}/messages/0123abcd/modify"
    assert post.content == b'{"addLabelIds":["Label_7"],"removeLabelIds":["INBOX"]}'


@pytest.mark.parametrize(
    ("names", "name", "code", "requests"),
    [
        (("ole",), "other", "invalid_input", 0),  # not configured: no request
        ((), "ole", "invalid_input", 0),
        (("Receipts",), "Receipts", "not_found", 1),  # two user labels match
        (("Missing",), "Missing", "not_found", 1),  # never created
        (("INBOX",), "INBOX", "not_found", 1),  # system label
        (("TRASH",), "trash", "not_found", 1),
    ],
)
def test_resolve_rejects(names: tuple[str, ...], name: str, code: str, requests: int) -> None:
    rec = Recorder(_labels)

    async def go() -> None:
        async with rec.client(move_label_names=names) as c:
            await c.resolve_move_label(name)

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == code
    assert len(rec.requests) == requests
    assert all(r.method == "GET" for r in rec.requests)


def test_resolve_rejects_bad_label_id() -> None:
    bad = {"labels": [{"id": "Label/../x", "name": "ole", "type": "user"}]}
    rec = Recorder(httpx2.Response(200, json=bad))

    async def go() -> None:
        async with rec.client(move_label_names=("ole",)) as c:
            await c.resolve_move_label("ole")

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "graph_error"


@pytest.mark.parametrize("label", ["Label_7", "TRASH", "INBOX", 7])
def test_move_requires_resolved_label(label: Any) -> None:
    rec = Recorder()

    async def go() -> None:
        async with rec.client(move_label_names=("ole",)) as c:
            await c.move_message("0123abcd", label)

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "invalid_input"
    assert rec.requests == []


def test_move_rejects_bad_message_id_before_request() -> None:
    rec = Recorder(_labels)

    async def go() -> None:
        async with rec.client(move_label_names=("ole",)) as c:
            label = await c.resolve_move_label("ole")
            await c.move_message("0123ABCD", label)

    with pytest.raises(GraphError):
        run(go())
    assert [r.method for r in rec.requests] == ["GET"]


@pytest.mark.parametrize("names", ["ole", ("ole,x",), ("",), (1,)])
def test_client_rejects_bad_move_names(names: Any) -> None:
    with pytest.raises(GraphError):
        Recorder().client(move_label_names=names)


@pytest.mark.parametrize("label", ["Label_x", "Label_", "label_7", "Lbl_7", "ABC", "Label_7a"])
def test_guard_requires_user_label_id_shape(label: str) -> None:
    with pytest.raises(WriteGuardError):
        check_google_request("POST", MOD, move_body(label), move_labels=frozenset({label}))


# Kelvin sign (U+212A) casefolds to "k"; long s (U+017F) casefolds to "s".
@pytest.mark.parametrize(
    ("real", "homoglyph"),
    [("Key", "\u212aey"), ("Kelvin", "\u212aelvin"), ("Notes", "Note\u017f"), ("Ask", "A\u017fk")],
)
def test_resolve_ignores_homoglyph_labels(real: str, homoglyph: str) -> None:
    labels = {
        "labels": [
            {"id": "Label_66", "name": homoglyph, "type": "user"},
            {"id": "Label_7", "name": real, "type": "user"},
        ]
    }
    rec = Recorder(httpx2.Response(200, json=labels))

    async def go() -> str:
        async with rec.client(move_label_names=(real,)) as c:
            return await c.resolve_move_label(real.upper())

    assert run(go()) == "Label_7"  # homoglyph neither matches nor makes it ambiguous


@pytest.mark.parametrize(("name", "homoglyph"), [("Key", "\u212aey"), ("Notes", "Note\u017f")])
def test_resolve_homoglyph_only_is_not_found(name: str, homoglyph: str) -> None:
    labels = {"labels": [{"id": "Label_66", "name": homoglyph, "type": "user"}]}
    rec = Recorder(httpx2.Response(200, json=labels))

    async def go() -> None:
        async with rec.client(move_label_names=(name,)) as c:
            await c.resolve_move_label(name)

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "not_found"


def test_resolve_rejects_homoglyph_request_name() -> None:
    rec = Recorder(_labels)

    async def go() -> None:
        async with rec.client(move_label_names=("Key",)) as c:
            await c.resolve_move_label("\u212aey")

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "invalid_input"
    assert rec.requests == []


def test_resolve_rejects_non_user_shaped_id() -> None:
    labels = {"labels": [{"id": "Custom_7", "name": "ole", "type": "user"}]}
    rec = Recorder(httpx2.Response(200, json=labels))

    async def go() -> None:
        async with rec.client(move_label_names=("ole",)) as c:
            await c.resolve_move_label("ole")

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "not_found"


def test_re_resolve_replaces_old_id() -> None:
    first = {"labels": [{"id": "Label_7", "name": "ole", "type": "user"}]}
    second = {
        "labels": [
            {"id": "Label_7", "name": "renamed", "type": "user"},
            {"id": "Label_9", "name": "Ole", "type": "user"},
        ]
    }
    rec = Recorder(
        httpx2.Response(200, json=first),
        httpx2.Response(200, json=second),
        httpx2.Response(200, json={}),
    )

    async def go() -> None:
        async with rec.client(move_label_names=("ole",)) as c:
            assert await c.resolve_move_label("ole") == "Label_7"
            assert await c.resolve_move_label("OLE") == "Label_9"
            with pytest.raises(GraphError) as e:
                await c.move_message("0123abcd", "Label_7")  # stale id: no request
            assert e.value.code == "invalid_input"
            await c.move_message("0123abcd", "Label_9")

    run(go())
    assert [r.method for r in rec.requests] == ["GET", "GET", "POST"]
    assert rec.requests[2].content == move_body("Label_9")


def test_guard_transport_uses_only_current_ids() -> None:
    first = {"labels": [{"id": "Label_7", "name": "ole", "type": "user"}]}
    second = {"labels": [{"id": "Label_9", "name": "ole", "type": "user"}]}
    rec = Recorder(httpx2.Response(200, json=first), httpx2.Response(200, json=second))

    async def go() -> None:
        async with rec.client(move_label_names=("ole",)) as c:
            await c.resolve_move_label("ole")
            await c.resolve_move_label("ole")
            # Bypass the client check: the transport guard itself must refuse the stale id.
            with pytest.raises(WriteGuardError):
                await c._http.post(
                    f"{GMAIL_BASE_URL}/messages/0123abcd/modify", content=move_body("Label_7")
                )

    run(go())
    assert [r.method for r in rec.requests] == ["GET", "GET"]
