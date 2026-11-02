from __future__ import annotations

import ast
import pathlib

import httpx2
import pytest

from hoot.google.client import (
    MARK_READ_BODY,
    MARK_UNREAD_BODY,
    WriteGuardError,
    check_google_request,
)

from .conftest import Recorder, run

G = "https://gmail.googleapis.com/gmail/v1/users/me"
C = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
MOD = f"{G}/messages/0123abcd/modify"


@pytest.mark.parametrize(
    "url",
    [
        f"{G}/profile",
        f"{G}/labels",
        f"{G}/labels/Label_1",
        f"{G}/messages?labelIds=INBOX&labelIds=UNREAD&q=from%3Aa+b&maxResults=50"
        "&pageToken=abc&includeSpamTrash=false",
        f"{G}/messages/0123abcd?format=metadata&metadataHeaders=From",
        f"{C}?singleEvents=true&orderBy=startTime&timeMin=2026-11-02T00%3A00%3A00%2B11%3A00"
        "&timeZone=Australia%2FSydney&maxResults=50&pageToken=t&q=x",
        f"{C}/abc_20261102",
        f"{C}/abc?timeZone=UTC",
    ],
)
def test_allowed_gets(url: str) -> None:
    check_google_request("GET", url, b"")


@pytest.mark.parametrize(
    "url",
    [
        "http://gmail.googleapis.com/gmail/v1/users/me/labels",
        "https://gmail.googleapis.com:8443/gmail/v1/users/me/labels",
        "https://u:p@gmail.googleapis.com/gmail/v1/users/me/labels",
        "https://gmail.googleapis.com/gmail/v1/users/other/labels",
        "https://gmail.googleapis.com/gmail/v1/users/me/labels#x",
        "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
        "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters",
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/0123abcd/attachments/x",
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/0123ABCD",
        "https://gmail.googleapis.com/gmail/v1/users/me/labels/..%2Fprofile",
        "https://gmail.googleapis.com/gmail/v1/users/me/labels/%41",
        "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages",
        "https://www.googleapis.com/gmail/v1/users/me/labels",
        "https://gmail.googleapis.com/calendar/v3/calendars/primary/events",
        "https://www.googleapis.com/calendar/v3/calendars/other/events",
        "https://www.googleapis.com/calendar/v3/users/me/calendarList",
        "https://evil.example.com/gmail/v1/users/me/labels",
        "https://oauth2.googleapis.com/token",
        # query injection
        f"{G}/labels?fields=*",
        f"{G}/profile?alt=media",
        f"{G}/messages?uploadType=media",
        f"{G}/messages?pageToken=a%26b%3Dc%20d",
        f"{G}/messages/0123abcd?format=raw%0A",
        f"{G}/messages/0123abcd?key=x",
        f"{C}?timeZone=UTC%0D%0AX",
        f"{C}/abc?q=x",
        "not a url",
    ],
)
def test_blocked_gets(url: str) -> None:
    with pytest.raises(WriteGuardError) as e:
        check_google_request("GET", url, b"")
    assert e.value.code == "invalid_input"


def test_get_with_body_blocked() -> None:
    with pytest.raises(WriteGuardError):
        check_google_request("GET", f"{G}/labels", b"x")


@pytest.mark.parametrize("body", [MARK_READ_BODY, MARK_UNREAD_BODY])
def test_modify_allowed(body: bytes) -> None:
    check_google_request("POST", MOD, body)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"{}",
        b'{"removeLabelIds": ["UNREAD"]}',
        b'{"removeLabelIds":["UNREAD","INBOX"]}',
        b'{"removeLabelIds":["INBOX"]}',
        b'{"addLabelIds":["TRASH"]}',
        b'{"addLabelIds":["UNREAD"],"removeLabelIds":["INBOX"]}',
        b'{"removeLabelIds":["UNREAD"],"removeLabelIds":["INBOX"]}',
        b'{"removeLabelIds":["UNREAD"]} ',
        b'{"raw":"x"}',
        b"not json",
    ],
)
def test_modify_other_bodies_blocked(body: bytes) -> None:
    with pytest.raises(WriteGuardError):
        check_google_request("POST", MOD, body)


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("POST", f"{G}/messages/send"),
        ("POST", f"{G}/messages/0123abcd/trash"),
        ("POST", f"{G}/messages/batchModify"),
        ("POST", f"{G}/drafts"),
        ("POST", f"{G}/messages/0123ABCD/modify"),
        ("POST", f"{G}/messages/0123abcd/modify?alt=json"),
        ("POST", f"{G}/messages/0123abcd/modify#x"),
        ("POST", f"{G}/messages/0123abcd/modify/"),
        ("POST", "https://gmail.googleapis.com/gmail/v1/users/other/messages/0123abcd/modify"),
        ("POST", "http://gmail.googleapis.com/gmail/v1/users/me/messages/0123abcd/modify"),
        ("POST", "https://oauth2.googleapis.com/revoke"),
        ("PUT", MOD),
        ("PATCH", MOD),
        ("DELETE", f"{G}/messages/0123abcd"),
        ("DELETE", f"{C}/abc"),
        ("POST", C),
        ("post", MOD),
    ],
)
def test_other_methods_and_paths_blocked(method: str, url: str) -> None:
    with pytest.raises(WriteGuardError):
        check_google_request(method, url, MARK_READ_BODY)


def test_transport_blocks_before_sending() -> None:
    rec = Recorder(httpx2.Response(200, json={}))
    client = rec.client()

    async def go() -> None:
        async with client:
            with pytest.raises(WriteGuardError):
                await client._http.post(MOD, content=b'{"raw":"x"}')
            with pytest.raises(WriteGuardError):
                await client._http.delete(f"{G}/messages/0123abcd")
            with pytest.raises(WriteGuardError):
                await client._http.get("https://evil.example.com/")

    run(go())
    assert rec.requests == []


def test_http_client_calls_limited_to_get_post_aclose() -> None:
    src = pathlib.Path(__file__).parents[3] / "src/hoot/google/client.py"
    tree = ast.parse(src.read_text())
    used = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "_http"
    }
    assert used <= {"get", "post", "aclose"}
    # Only constant bodies are ever posted.
    posts = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "post"
    ]
    assert len(posts) == 1
    assert {kw.arg for kw in posts[0].keywords} == {"content", "headers"}
