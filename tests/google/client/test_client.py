from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest

from hoot.google import GoogleClient
from hoot.google.client import EVENTS_URL, GMAIL_BASE_URL
from hoot.graph.errors import GraphError

from .conftest import TOKEN, Recorder, run, token

START = datetime(2026, 11, 2, tzinfo=UTC)
END = START + timedelta(days=7)


def _ids_page(*ids: str, token: str | None = None) -> httpx2.Response:
    body: dict[str, Any] = {"messages": [{"id": i, "threadId": i} for i in ids]}
    if token:
        body["nextPageToken"] = token
    return httpx2.Response(200, json=body)


def test_list_labels_sends_bearer_and_url() -> None:
    rec = Recorder(httpx2.Response(200, json={"labels": [{"id": "INBOX"}, "junk"]}))

    async def go() -> list[dict[str, Any]]:
        async with rec.client() as c:
            return await c.list_labels()

    assert run(go()) == [{"id": "INBOX"}]
    req = rec.requests[0]
    assert str(req.url) == f"{GMAIL_BASE_URL}/labels"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert req.method == "GET"


def test_get_label_profile() -> None:
    rec = Recorder(
        httpx2.Response(200, json={"id": "Label_1", "messagesUnread": 2}),
        httpx2.Response(200, json={"emailAddress": "user1@example.com"}),
    )

    async def go() -> tuple[dict[str, Any], dict[str, Any]]:
        async with rec.client() as c:
            return await c.get_label("Label_1"), await c.get_profile()

    label, profile = run(go())
    assert label["messagesUnread"] == 2
    assert profile["emailAddress"] == "user1@example.com"
    assert rec.requests[0].url.path.endswith("/labels/Label_1")
    assert rec.requests[1].url.path.endswith("/profile")


def test_list_message_ids_params_and_paging() -> None:
    rec = Recorder(
        _ids_page(
            "0123abcd",
            "0123abce",
            token="FAKEpagetoken1",  # noqa: S106
        ),
        _ids_page("0123abcf"),
    )

    async def go() -> list[tuple[list[str], str | None]]:
        async with rec.client() as c:
            first = await c.list_message_ids(
                label_ids=("INBOX", "UNREAD"),
                q="before:1700000000",
                max_results=50,
                page_token=None,
                include_spam_trash=False,
            )
            second = await c.list_message_ids(
                label_ids=(),
                q=None,
                max_results=10,
                page_token=first[1],
                include_spam_trash=True,
            )
            return [first, second]

    first, second = run(go())
    assert first == (["0123abcd", "0123abce"], "FAKEpagetoken1")
    assert second == (["0123abcf"], None)
    p0 = rec.requests[0].url.params
    assert p0.get_list("labelIds") == ["INBOX", "UNREAD"]
    assert p0["q"] == "before:1700000000"
    assert p0["maxResults"] == "50"
    assert p0["includeSpamTrash"] == "false"
    assert "pageToken" not in p0
    p1 = rec.requests[1].url.params
    assert p1["pageToken"] == "FAKEpagetoken1"
    assert p1["includeSpamTrash"] == "true"
    assert "labelIds" not in p1 and "q" not in p1


@pytest.mark.parametrize(
    "kw",
    [
        {"label_ids": ("INBOX/x",)},
        {"label_ids": ["INBOX"]},
        {"label_ids": ("A",) * 11},
        {"q": 'a"b'},
        {"max_results": 0},
        {"max_results": 51},
        {"max_results": True},
        {"page_token": "https://evil.example.com/"},
        {"include_spam_trash": "yes"},
    ],
)
def test_list_message_ids_rejects_before_request(kw: dict[str, Any]) -> None:
    rec = Recorder()
    args: dict[str, Any] = {
        "label_ids": (),
        "q": None,
        "max_results": 10,
        "page_token": None,
        "include_spam_trash": False,
    } | kw

    async def go() -> None:
        async with rec.client() as c:
            await c.list_message_ids(**args)

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "invalid_input"
    assert rec.requests == []


@pytest.mark.parametrize(
    "body",
    [
        {"messages": [{"id": "../x"}]},
        {"messages": [{"id": "0123abcd"}], "nextPageToken": "https://evil.example.com/p"},
        {"messages": "x"},
        {"messages": ["x"]},
    ],
)
def test_list_message_ids_bad_response(body: dict[str, Any]) -> None:
    rec = Recorder(httpx2.Response(200, json=body))

    async def go() -> None:
        async with rec.client() as c:
            await c.list_message_ids(
                label_ids=(), q=None, max_results=5, page_token=None, include_spam_trash=False
            )

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "graph_error"


def test_get_message_formats() -> None:
    rec = Recorder(httpx2.Response(200, json={"id": "0123abcd"}), httpx2.Response(200, json={}))

    async def go() -> None:
        async with rec.client() as c:
            await c.get_message("0123abcd", fmt="metadata")
            await c.get_message("0123abcd", fmt="full")
            with pytest.raises(GraphError):
                await c.get_message("0123abcd", fmt="raw")  # type: ignore[arg-type]
            with pytest.raises(GraphError):
                await c.get_message("../profile", fmt="full")

    run(go())
    assert len(rec.requests) == 2
    p0 = rec.requests[0].url.params
    assert p0["format"] == "metadata"
    assert p0.get_list("metadataHeaders") == ["From", "Subject", "To", "Cc", "Date"]
    assert rec.requests[1].url.params["format"] == "full"
    assert rec.requests[1].url.path.endswith("/messages/0123abcd")


def test_get_messages_metadata_order_and_errors() -> None:
    def handler(req: httpx2.Request) -> httpx2.Response:
        mid = req.url.path.rsplit("/", 1)[1]
        if mid == "0000dead":
            return httpx2.Response(404)
        return httpx2.Response(200, json={"id": mid})

    rec = Recorder(*([handler] * 3))

    async def go() -> list[dict[str, Any] | GraphError]:
        async with rec.client() as c:
            return await c.get_messages_metadata(["0123abcd", "0000dead", "bad", "0123abce"])

    out = run(go())
    assert out[0] == {"id": "0123abcd"}
    assert isinstance(out[1], GraphError) and out[1].code == "not_found"
    assert isinstance(out[2], GraphError) and out[2].code == "invalid_input"
    assert out[3] == {"id": "0123abce"}
    assert len(rec.requests) == 3


def test_get_messages_metadata_caps() -> None:
    rec = Recorder()

    async def go(ids: Any, conc: int) -> None:
        async with rec.client() as c:
            await c.get_messages_metadata(ids, conc)

    for ids, conc in (
        (["0123abcd"] * 51, 4),
        (["0123abcd"], 5),
        (["0123abcd"], 0),
        ("0123abcd", 1),
    ):
        with pytest.raises(GraphError):
            run(go(ids, conc))
    assert rec.requests == []


@pytest.mark.parametrize(
    ("unread", "body"),
    [(False, b'{"removeLabelIds":["UNREAD"]}'), (True, b'{"addLabelIds":["UNREAD"]}')],
)
def test_set_message_unread(unread: bool, body: bytes) -> None:
    rec = Recorder(httpx2.Response(200, json={"id": "0123abcd", "snippet": "secret"}))

    async def go() -> None:
        async with rec.client() as c:
            await c.set_message_unread("0123abcd", unread)

    run(go())
    req = rec.requests[0]
    assert req.method == "POST"
    assert str(req.url) == f"{GMAIL_BASE_URL}/messages/0123abcd/modify"
    assert req.content == body
    assert req.headers["content-type"] == "application/json"


@pytest.mark.parametrize(
    ("mid", "unread"),
    [("0123ABCD", True), ("x/../send", True), ("0123abcd", 1), ("0123abcd", None)],
)
def test_set_message_unread_rejects(mid: str, unread: Any) -> None:
    rec = Recorder()

    async def go() -> None:
        async with rec.client() as c:
            await c.set_message_unread(mid, unread)

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "invalid_input"
    assert rec.requests == []


def test_post_retried_only_with_retry_after() -> None:
    rec = Recorder(
        httpx2.Response(503, headers={"Retry-After": "2"}),
        httpx2.Response(503),
    )

    async def go() -> None:
        async with rec.client() as c:
            await c.set_message_unread("0123abcd", False)

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "throttled"
    assert rec.sleeps == [2.0]
    assert len(rec.requests) == 2


def test_list_events_params_paging_truncated() -> None:
    rec = Recorder(
        httpx2.Response(200, json={"items": [{"id": "a"}], "nextPageToken": "t1"}),
        httpx2.Response(200, json={"items": [{"id": "b"}, 3], "nextPageToken": "t2"}),
    )

    async def go() -> tuple[list[dict[str, Any]], bool]:
        async with rec.client() as c:
            return await c.list_events(
                time_min=START,
                time_max=END,
                time_zone="Australia/Sydney",
                q="standup",
                max_results=100,
                max_pages=2,
            )

    items, truncated = run(go())
    assert items == [{"id": "a"}, {"id": "b"}]
    assert truncated is True
    p0 = rec.requests[0].url.params
    assert str(rec.requests[0].url).startswith(EVENTS_URL + "?")
    assert p0["singleEvents"] == "true" and p0["orderBy"] == "startTime"
    assert p0["timeMin"] == "2026-11-02T00:00:00+00:00"
    assert p0["timeMax"] == "2026-11-09T00:00:00+00:00"
    assert p0["timeZone"] == "Australia/Sydney"
    assert p0["maxResults"] == "100" and p0["q"] == "standup"
    assert "pageToken" not in p0
    assert rec.requests[1].url.params["pageToken"] == "t1"


def test_list_events_not_truncated_and_bad_token() -> None:
    rec = Recorder(
        httpx2.Response(200, json={"items": [{"id": "a"}]}),
        httpx2.Response(200, json={"items": [], "nextPageToken": "http://x/y"}),
    )

    async def go() -> tuple[list[dict[str, Any]], bool]:
        async with rec.client() as c:
            return await c.list_events(
                time_min=START,
                time_max=END,
                time_zone="UTC",
                q=None,
                max_results=10,
                max_pages=5,
            )

    assert run(go()) == ([{"id": "a"}], False)
    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "graph_error"


@pytest.mark.parametrize(
    "kw",
    [
        {"time_min": END, "time_max": START},
        {"time_max": START + timedelta(days=367)},
        {"time_min": datetime(2026, 11, 2)},
        {"time_zone": "UTC\r\nX"},
        {"max_results": 101},
        {"max_pages": 0},
        {"max_pages": 11},
        {"q": "a\\b"},
    ],
)
def test_list_events_rejects(kw: dict[str, Any]) -> None:
    rec = Recorder()
    args: dict[str, Any] = {
        "time_min": START,
        "time_max": END,
        "time_zone": "UTC",
        "q": None,
        "max_results": 10,
        "max_pages": 1,
    } | kw

    async def go() -> None:
        async with rec.client() as c:
            await c.list_events(**args)

    with pytest.raises(GraphError):
        run(go())
    assert rec.requests == []


def test_get_event() -> None:
    rec = Recorder(httpx2.Response(200, json={"id": "abc_1"}))

    async def go() -> dict[str, Any]:
        async with rec.client() as c:
            with pytest.raises(GraphError):
                await c.get_event("abc/../x", time_zone="UTC")
            return await c.get_event("abc_1", time_zone="Australia/Sydney")

    assert run(go()) == {"id": "abc_1"}
    assert rec.requests[0].url.path == "/calendar/v3/calendars/primary/events/abc_1"
    assert rec.requests[0].url.params["timeZone"] == "Australia/Sydney"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "invalid_input"),
        (401, "auth_required"),
        (403, "forbidden"),
        (404, "not_found"),
        (409, "graph_error"),
        (429, "throttled"),
        (500, "graph_error"),
        (502, "graph_error"),
        (503, "throttled"),
    ],
)
def test_error_mapping_no_body_echo(
    status: int, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "SECRETBODY user1@example.com"  # noqa: S105
    rec = Recorder(httpx2.Response(status, json={"error": {"message": secret}}))

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    with caplog.at_level(logging.DEBUG, logger="hoot"), pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == code
    assert secret not in str(e.value) and secret not in repr(e.value)
    assert secret not in caplog.text and TOKEN not in caplog.text
    assert "gmail.googleapis.com" not in caplog.text
    assert len(rec.requests) == 1  # no Retry-After → no retry


def test_retry_with_retry_after_then_success() -> None:
    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": "1"}),
        httpx2.Response(503, headers={"Retry-After": "999"}),
        httpx2.Response(200, json={"emailAddress": "user1@example.com"}),
    )

    async def go() -> dict[str, Any]:
        async with rec.client() as c:
            return await c.get_profile()

    assert run(go())["emailAddress"] == "user1@example.com"
    assert rec.sleeps == [1.0, 30.0]


def test_retry_limited_to_three() -> None:
    rec = Recorder(*[httpx2.Response(429, headers={"Retry-After": "0"}) for _ in range(4)])

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "throttled"
    assert len(rec.requests) == 4


def test_rate_limit_403() -> None:
    body = {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}
    rec = Recorder(
        httpx2.Response(403, json=body, headers={"Retry-After": "1"}),
        httpx2.Response(403, json=body),
    )

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "throttled"
    assert rec.sleeps == [1.0]


def test_500_not_retried_and_bad_retry_after() -> None:
    rec = Recorder(
        httpx2.Response(500, headers={"Retry-After": "1"}),
        httpx2.Response(429, headers={"Retry-After": "soon"}),
    )

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    for code in ("graph_error", "throttled"):
        with pytest.raises(GraphError) as e:
            run(go())
        assert e.value.code == code
    assert rec.sleeps == []


def test_redirect_not_followed() -> None:
    rec = Recorder(httpx2.Response(302, headers={"Location": "https://evil.example.com/"}))

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "graph_error"
    assert len(rec.requests) == 1


def test_non_json_and_non_object() -> None:
    rec = Recorder(httpx2.Response(200, content=b"<html>"), httpx2.Response(200, json=[1]))

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    for _ in range(2):
        with pytest.raises(GraphError) as e:
            run(go())
        assert e.value.code == "graph_error"


def test_transport_errors() -> None:
    def timeout(req: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("t", request=req)

    def boom(req: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("c", request=req)

    rec = Recorder(timeout, boom)

    async def go() -> None:
        async with rec.client() as c:
            await c.get_profile()

    for code in ("timeout", "graph_error"):
        with pytest.raises(GraphError) as e:
            run(go())
        assert e.value.code == code


def test_token_provider_failure_is_auth_required() -> None:
    async def bad() -> str:
        raise RuntimeError("refresh_token=abc")

    async def empty() -> str:
        return ""

    for provider in (bad, empty):
        client = GoogleClient(
            provider, transport=httpx2.MockTransport(lambda r: httpx2.Response(200))
        )

        async def go(c: GoogleClient = client) -> None:
            async with c:
                await c.get_profile()

        with pytest.raises(GraphError) as e:
            run(go())
        assert e.value.code == "auth_required"
        assert e.value.__cause__ is None


def test_deadline() -> None:
    import asyncio

    async def slow(req: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(1)
        return httpx2.Response(200, json={})

    class Slow(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
            return await slow(request)

    async def go() -> None:
        async with GoogleClient(lambda: _tok(), transport=Slow(), deadline=0.01) as c:
            await c.get_profile()

    async def _tok() -> str:
        return TOKEN

    with pytest.raises(GraphError) as e:
        run(go())
    assert e.value.code == "timeout"
    with pytest.raises(GraphError):
        GoogleClient(_tok, deadline=0)


def test_repr_has_no_secrets() -> None:
    assert repr(Recorder().client()) == "GoogleClient()"


async def _chunks(total: int, size: int = 1024 * 1024) -> Any:
    sent = 0
    while sent < total:
        yield b" " * min(size, total - sent)
        sent += size


def test_response_size_capped() -> None:
    from hoot.graph.limits import MAX_RESPONSE_BYTES

    big = MAX_RESPONSE_BYTES + 1
    rec = Recorder(
        httpx2.Response(200, content=b" " * big),  # declared Content-Length over the cap
        httpx2.Response(200, content=_chunks(big)),  # streamed, no Content-Length
        httpx2.Response(200, content=b'{"emailAddress": "user1@example.com"}'),
    )

    async def go() -> dict[str, Any]:
        async with rec.client() as c:
            return await c.get_profile()

    for _ in range(2):
        with pytest.raises(GraphError) as e:
            run(go())
        assert e.value.code == "graph_error"
    assert run(go()) == {"emailAddress": "user1@example.com"}


def test_get_labels_one_deadline_and_per_label_errors() -> None:
    rec = Recorder(
        httpx2.Response(200, json={"id": "Label_1"}),
        httpx2.Response(404, json={"error": {"code": 404}}),
    )

    async def go() -> list[Any]:
        async with rec.client() as c:
            return await c.get_labels(["Label_1", "Label_2", "bad id/.."], concurrency=1)

    out = run(go())
    assert out[0] == {"id": "Label_1"}
    assert isinstance(out[1], GraphError) and out[1].code == "not_found"
    assert isinstance(out[2], GraphError) and out[2].code == "invalid_input"
    assert len(rec.requests) == 2


# --- configured calendars (#55) -------------------------------------------------

HOLIDAY = "en.australian#holiday@group.v.calendar.google.com"
HOLIDAY_PATH = (
    b"/calendar/v3/calendars/en.australian%23holiday%40group.v.calendar.google.com/events"
)


def _events_kw(**kw: Any) -> dict[str, Any]:
    return {
        "time_min": START,
        "time_max": END,
        "time_zone": "UTC",
        "q": None,
        "max_results": 10,
        "max_pages": 1,
    } | kw


def test_calendar_id_encoded_exactly_once() -> None:
    rec = Recorder(
        httpx2.Response(200, json={"items": [{"id": "a"}]}),
        httpx2.Response(200, json={"id": "abc_1"}),
    )

    async def go() -> None:
        async with rec.client(calendar_ids=["primary", HOLIDAY]) as c:
            assert await c.list_events(**_events_kw(calendar_id=HOLIDAY)) == ([{"id": "a"}], False)
            await c.get_event("abc_1", time_zone="UTC", calendar_id=HOLIDAY)

    run(go())
    assert rec.requests[0].url.raw_path.split(b"?")[0] == HOLIDAY_PATH
    assert rec.requests[1].url.raw_path.split(b"?")[0] == HOLIDAY_PATH + b"/abc_1"


@pytest.mark.parametrize("cid", ["other", "primary", "a/b", "a%40b", "", "..", 3])
def test_unconfigured_or_invalid_calendar_rejected_before_request(cid: Any) -> None:
    rec = Recorder()

    async def go() -> None:
        async with rec.client(calendar_ids=[HOLIDAY]) as c:
            with pytest.raises(GraphError) as e:
                await c.list_events(**_events_kw(calendar_id=cid))
            assert e.value.code == "invalid_input"
            with pytest.raises(GraphError):
                await c.get_event("abc", time_zone="UTC", calendar_id=cid)
            with pytest.raises(GraphError):
                await c.list_events_many([HOLIDAY, cid], **_events_kw())

    run(go())
    assert rec.requests == []


@pytest.mark.parametrize(
    "ids",
    [[], ["a/b"], ["primary", "primary"], [f"c{i}" for i in range(11)], "primary", [".."]],
)
def test_client_rejects_bad_calendar_allowlist(ids: Any) -> None:
    with pytest.raises(GraphError):
        GoogleClient(token, calendar_ids=ids)


def test_list_events_many_concurrent_per_calendar_errors() -> None:
    def route(request: httpx2.Request) -> httpx2.Response:
        if b"holiday" in request.url.raw_path:
            return httpx2.Response(404, json={})
        return httpx2.Response(200, json={"items": [{"id": "p"}], "nextPageToken": "t"})

    rec = Recorder(route, route)

    async def go() -> list[Any]:
        async with rec.client(calendar_ids=["primary", HOLIDAY]) as c:
            return await c.list_events_many(["primary", HOLIDAY], **_events_kw())

    first, second = run(go())
    assert first == ([{"id": "p"}], True)
    assert isinstance(second, GraphError) and second.code == "not_found"
    assert len(rec.requests) == 2


def test_list_events_many_one_overall_deadline() -> None:
    async def slow_token() -> str:
        await asyncio.sleep(0.2)
        return TOKEN

    async def go() -> None:
        client = GoogleClient(
            slow_token,
            transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json={})),
            deadline=0.05,
            calendar_ids=["primary", HOLIDAY],
        )
        async with client:
            with pytest.raises(GraphError) as e:
                await client.list_events_many(["primary", HOLIDAY], **_events_kw())
            assert e.value.code == "timeout"

    run(go())


def test_list_events_many_unexpected_error_cancels_siblings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled: list[str] = []

    async def fake_run(url: str, base: Any, pages: Any) -> Any:
        if "holiday" in url:
            raise RuntimeError("boom")
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.append(url)
            raise
        return [], False

    async def go() -> None:
        client = GoogleClient(
            token,
            transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json={})),
            calendar_ids=["primary", HOLIDAY],
        )
        monkeypatch.setattr(client, "_list_events_run", fake_run)
        async with client:
            with pytest.raises(RuntimeError, match="boom"):
                await client.list_events_many(["primary", HOLIDAY], **_events_kw())

    run(go())
    assert len(cancelled) == 1 and "primary" in cancelled[0]
