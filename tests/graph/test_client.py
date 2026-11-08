from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest

from hoot.graph import GRAPH_BASE_URL, GraphClient, GraphError, Query
from hoot.graph.client import WriteGuardError, check_request, is_allowed_next_link
from hoot.logging import QUIET_LOGGERS, setup_logging

TOKEN = "eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0.c2lnbmF0dXJl"  # noqa: S105
Handler = Callable[[httpx2.Request], httpx2.Response]


async def _token() -> str:
    return TOKEN


class Recorder:
    def __init__(self, *responses: httpx2.Response | Handler) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []
        self.sleeps: list[float] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        nxt = self.responses.pop(0)
        return nxt if isinstance(nxt, httpx2.Response) else nxt(request)

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)

    def client(self, tz: str = "Australia/Sydney", **kw: Any) -> GraphClient:
        return GraphClient(
            _token, tz, transport=httpx2.MockTransport(self.handler), sleep=self.sleep, **kw
        )


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def _get(c: GraphClient, path: str, *a: Any, **kw: Any) -> dict[str, Any]:
    async with c:
        return await c.get(path, *a, **kw)


async def _pages(c: GraphClient, path: str, *a: Any, **kw: Any) -> list[dict[str, Any]]:
    async with c:
        return await c.paginate(path, *a, **kw)


def test_get_sends_auth_prefer_and_base_url() -> None:
    rec = Recorder(httpx2.Response(200, json={"id": "1"}))
    data = run(_get(rec.client(), "/me/messages", Query(top=5), body_text=True))
    assert data == {"id": "1"}
    req = rec.requests[0]
    assert str(req.url) == f"{GRAPH_BASE_URL}/me/messages?%24top=5"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert req.headers["prefer"] == (
        'outlook.timezone="Australia/Sydney", outlook.body-content-type="text"'
    )


def test_prefer_without_body_text() -> None:
    rec = Recorder(httpx2.Response(200, json={}))
    run(_get(rec.client("UTC"), "/me"))
    assert rec.requests[0].headers["prefer"] == 'outlook.timezone="UTC"'


def test_timeout_is_10s() -> None:
    rec = Recorder(httpx2.Response(200, json={}))
    run(_get(rec.client(), "/me"))
    assert rec.requests[0].extensions["timeout"]["read"] == 10.0


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "auth_required"),
        (403, "forbidden"),
        (404, "not_found"),
        (500, "graph_error"),
        (400, "invalid_input"),
    ],
)
def test_error_mapping_never_echoes_body(status: int, code: str) -> None:
    body = {"error": {"message": f"secret mail content {TOKEN}"}}
    rec = Recorder(httpx2.Response(status, json=body, headers={"request-id": "abc-123"}))
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), "/me"))
    assert ei.value.code == code
    assert ei.value.request_id == "abc-123"
    assert "secret" not in str(ei.value)
    assert TOKEN not in str(ei.value) and TOKEN not in repr(ei.value)
    assert ei.value.__cause__ is None


def test_retry_honours_retry_after_and_caps() -> None:
    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": "2"}),
        httpx2.Response(503, headers={"Retry-After": "999"}),
        httpx2.Response(429),
        httpx2.Response(200, json={"ok": True}),
    )
    assert run(_get(rec.client(), "/me")) == {"ok": True}
    assert rec.sleeps == [2.0, 30.0, 1.0]
    assert len(rec.requests) == 4


def test_retry_gives_up_after_3() -> None:
    rec = Recorder(*[httpx2.Response(429, headers={"Retry-After": "1"}) for _ in range(4)])
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), "/me"))
    assert ei.value.code == "throttled"
    assert len(rec.requests) == 4
    assert len(rec.sleeps) == 3


def test_timeout_maps_to_timeout() -> None:
    def boom(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("timed out", request=request)

    rec = Recorder(boom)
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), "/me"))
    assert ei.value.code == "timeout"


def test_transport_error_maps_to_graph_error() -> None:
    def boom(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"fail {request.url}", request=request)

    rec = Recorder(boom)
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), "/me"))
    assert ei.value.code == "graph_error"
    assert "graph.microsoft.com" not in str(ei.value)


def test_non_json_and_non_object_body() -> None:
    rec = Recorder(httpx2.Response(200, content=b"<html>"), httpx2.Response(200, json=[1]))
    for _ in range(2):
        with pytest.raises(GraphError) as ei:
            run(_get(rec.client(), "/me"))
        assert ei.value.code == "graph_error"


@pytest.mark.parametrize(
    "path",
    [
        "me",
        "//evil.com/x",
        "/me?$filter=x",
        "/me/../x",
        "/me/%2E%2E/x",
        "/me#x",
        "/me x",
        "/me\\x",
        "/me/./x",
    ],
)
def test_bad_paths_rejected(path: str) -> None:
    rec = Recorder()
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), path))
    assert ei.value.code == "invalid_input"
    assert rec.requests == []


@pytest.mark.parametrize(
    "tz", ['UTC", x="y', "", "Europe/Zürich", "東京", "a b", "x" * 65, "UTC\n", "a;b"]
)
def test_bad_timezone_rejected(tz: str) -> None:
    with pytest.raises(GraphError) as ei:
        GraphClient(_token, tz)
    assert ei.value.code == "invalid_input"


@pytest.mark.parametrize("tz", ["UTC", "Etc/GMT+10", "America/Port-au-Prince", "Europe/Kyiv"])
def test_good_timezone_accepted(tz: str) -> None:
    run(GraphClient(_token, tz).aclose())


def _page(items: list[int], next_link: str | None = None) -> httpx2.Response:
    body: dict[str, Any] = {"value": [{"n": i} for i in items]}
    if next_link:
        body["@odata.nextLink"] = next_link
    return httpx2.Response(200, json=body)


def test_paginate_follows_next_link_and_limits() -> None:
    nxt = f"{GRAPH_BASE_URL}/me/messages?$skiptoken=abc"
    rec = Recorder(_page([1, 2], nxt), _page([3, 4], nxt))
    items = run(_pages(rec.client(), "/me/messages", Query(top=2), limit=3))
    assert items == [{"n": 1}, {"n": 2}, {"n": 3}]
    assert len(rec.requests) == 2
    assert rec.requests[1].url.path == "/v1.0/me/messages"
    assert rec.requests[1].url.params["$skiptoken"] == "abc"
    assert rec.requests[1].headers["authorization"] == f"Bearer {TOKEN}"


def test_paginate_page_cap() -> None:
    nxt = f"{GRAPH_BASE_URL}/me/messages?$skiptoken=abc"
    rec = Recorder(*[_page([i], nxt) for i in range(5)])
    items = run(_pages(rec.client(), "/me/messages", limit=100, max_pages=3))
    assert len(items) == 3
    assert len(rec.requests) == 3


def test_paginate_stops_on_disallowed_next_link() -> None:
    rec = Recorder(_page([1], "https://evil.example/v1.0/me"))
    assert run(_pages(rec.client(), "/me/messages")) == [{"n": 1}]
    assert len(rec.requests) == 1


@pytest.mark.parametrize("limit", [0, 101, -1])
def test_paginate_limit_cap(limit: int) -> None:
    with pytest.raises(GraphError) as ei:
        run(_pages(Recorder().client(), "/me/messages", limit=limit))
    assert ei.value.code == "invalid_input"


async def _page_flag(c: GraphClient, *a: Any, **kw: Any) -> tuple[list[dict[str, Any]], bool]:
    async with c:
        return await c.paginate_page(*a, **kw)


NEXT = f"{GRAPH_BASE_URL}/me/events?$skiptoken=abc"


@pytest.mark.parametrize(
    ("pages", "limit", "max_pages", "count", "truncated"),
    [
        ([([1, 2], None)], 5, 10, 2, False),  # short last page
        ([([1, 2], None)], 2, 10, 2, False),  # exactly limit, no nextLink
        ([([1, 2], NEXT)], 2, 10, 2, True),  # exactly limit, nextLink pending
        ([([1, 2, 3], None)], 2, 10, 2, True),  # page larger than limit
        ([([1], NEXT), ([2], NEXT)], 10, 2, 2, True),  # max_pages hit with nextLink
        ([([1], NEXT), ([2], None)], 10, 2, 2, False),  # max_pages hit, no nextLink
        ([([1], "https://evil.example/v1.0/me")], 10, 10, 1, True),  # disallowed link
    ],
)
def test_paginate_page_truncated_flag(
    pages: list[tuple[list[int], str | None]],
    limit: int,
    max_pages: int,
    count: int,
    truncated: bool,
) -> None:
    rec = Recorder(*[_page(items, link) for items, link in pages])
    items, flag = run(_page_flag(rec.client(), "/me/events", None, limit, max_pages))
    assert len(items) == count
    assert flag is truncated


def test_paginate_page_two_full_pages_with_next_link_is_truncated() -> None:
    rec = Recorder(_page(list(range(50)), NEXT), _page(list(range(50, 100)), NEXT))
    items, flag = run(_page_flag(rec.client(), "/me/events", None, 100))
    assert len(items) == 100 and flag is True
    rec = Recorder(_page(list(range(50)), NEXT), _page(list(range(50, 100))))
    items, flag = run(_page_flag(rec.client(), "/me/events", None, 100))
    assert len(items) == 100 and flag is False


def test_paginate_missing_value() -> None:
    rec = Recorder(httpx2.Response(200, json={"x": 1}))
    with pytest.raises(GraphError):
        run(_pages(rec.client(), "/me/messages"))


@pytest.mark.parametrize(
    ("link", "ok"),
    [
        ("https://graph.microsoft.com/v1.0/me/messages?$skip=10", True),
        ("http://graph.microsoft.com/v1.0/me", False),
        ("https://graph.microsoft.com/beta/me", False),
        ("https://graph.microsoft.com.evil.com/v1.0/me", False),
        ("https://evil.com/v1.0/me", False),
        ("https://user@graph.microsoft.com/v1.0/me", False),
        ("https://graph.microsoft.com:8443/v1.0/me", False),
        ("https://graph.microsoft.com/v1.0/../beta/me", False),
        ("/v1.0/me", False),
        (123, False),
        ("https://GRAPH.MICROSOFT.COM/v1.0/me", True),
        ("https://graph.microsoft.com/v1.0/%2e%2e/beta/me", False),
        ("https://graph.microsoft.com/v1.0/%2E%2E/beta/me", False),
        ("https://graph.microsoft.com/v1.0", False),
        ("https://graph.microsoft.com/v1.0me", False),
        ("https://graph.microsoft.com./v1.0/me", False),
    ],
)
def test_next_link_allowlist(link: object, ok: bool) -> None:
    assert is_allowed_next_link(link) is ok


def test_client_never_logs_urls_or_tokens(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    root = logging.getLogger()
    saved = {n: logging.getLogger(n).level for n in (*QUIET_LOGGERS, "hoot")}
    handler = setup_logging("DEBUG")  # hoot at DEBUG; httpx2/httpcore2/msal forced WARNING
    try:
        _exercise_client()
    finally:
        root.removeHandler(handler)
        for name, level in saved.items():
            logging.getLogger(name).setLevel(level)
    assert caplog.records, "expected some log output"
    assert any(r.name.startswith("hoot.") for r in caplog.records)
    for record in caplog.records:
        text = record.getMessage()
        assert TOKEN not in text
        assert "Bearer" not in text
        assert "graph.microsoft.com" not in text
        assert "secretterm" not in text
        assert "evil.example" not in text


def _exercise_client() -> None:
    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": "0"}),
        _page([1], f"{GRAPH_BASE_URL}/me/messages?$search=secretterm"),
        _page([2], "https://evil.example/v1.0/x?secretterm"),
    )
    run(_pages(rec.client(), "/me/messages", Query(search="secretterm")))
    rec2 = Recorder(httpx2.Response(404, json={"error": "secretterm"}))
    with pytest.raises(GraphError):
        run(_get(rec2.client(), "/me/messages/secretterm"))


# --- review follow-ups -------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("-5", 0.0),
        ("nan", 1.0),
        ("inf", 1.0),
        ("garbage", 1.0),
        ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0),  # HTTP-date in the past
    ],
)
def test_retry_after_variants(header: str, expected: float) -> None:
    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": header}),
        httpx2.Response(200, json={}),
    )
    run(_get(rec.client(), "/me"))
    assert rec.sleeps == [expected]


def test_retry_after_future_http_date_capped() -> None:
    from email.utils import format_datetime

    future = format_datetime(datetime.now(UTC) + timedelta(hours=1), usegmt=True)
    rec = Recorder(
        httpx2.Response(503, headers={"Retry-After": future}),
        httpx2.Response(200, json={}),
    )
    run(_get(rec.client(), "/me"))
    assert rec.sleeps == [30.0]


def test_503_exhaustion() -> None:
    rec = Recorder(*[httpx2.Response(503) for _ in range(4)])
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), "/me"))
    assert ei.value.code == "throttled"
    assert len(rec.requests) == 4


def test_token_fetched_per_attempt() -> None:
    calls: list[int] = []

    async def tok() -> str:
        calls.append(1)
        return f"t{len(calls)}"

    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": "0"}), httpx2.Response(200, json={})
    )
    c = GraphClient(tok, "UTC", transport=httpx2.MockTransport(rec.handler), sleep=rec.sleep)
    run(_get(c, "/me"))
    assert [r.headers["authorization"] for r in rec.requests] == ["Bearer t1", "Bearer t2"]


def test_raising_token_provider_maps_to_auth_required() -> None:
    async def tok() -> str:
        raise RuntimeError(f"msal blew up {TOKEN}")

    rec = Recorder()
    c = GraphClient(tok, "UTC", transport=httpx2.MockTransport(rec.handler), sleep=rec.sleep)
    with pytest.raises(GraphError) as ei:
        run(_get(c, "/me"))
    assert ei.value.code == "auth_required"
    assert ei.value.__cause__ is None and ei.value.__suppress_context__
    assert TOKEN not in str(ei.value)
    assert rec.requests == []


def test_overall_deadline_maps_to_timeout() -> None:
    rec = Recorder(*[httpx2.Response(429, headers={"Retry-After": "5"}) for _ in range(4)])

    async def real_sleep(delay: float) -> None:
        await asyncio.sleep(delay)

    c = GraphClient(
        _token, "UTC", transport=httpx2.MockTransport(rec.handler), sleep=real_sleep, deadline=0.05
    )
    with pytest.raises(GraphError) as ei:
        run(_get(c, "/me"))
    assert ei.value.code == "timeout"
    rec2 = Recorder(*[httpx2.Response(429, headers={"Retry-After": "5"}) for _ in range(4)])
    c2 = GraphClient(
        _token, "UTC", transport=httpx2.MockTransport(rec2.handler), sleep=real_sleep, deadline=0.05
    )
    with pytest.raises(GraphError) as ei:
        run(_pages(c2, "/me/messages"))
    assert ei.value.code == "timeout"


def test_bad_deadline_rejected() -> None:
    with pytest.raises(GraphError):
        GraphClient(_token, "UTC", deadline=0)


def test_paginate_skips_non_dict_items() -> None:
    rec = Recorder(httpx2.Response(200, json={"value": [1, "x", None, [], {"n": 1}]}))
    assert run(_pages(rec.client(), "/me/messages")) == [{"n": 1}]


def test_raw_params_mapping_rejected() -> None:
    rec = Recorder()
    with pytest.raises(GraphError) as ei:
        run(_get(rec.client(), "/me", query={"$filter": "x"}))
    assert ei.value.code == "invalid_input"
    assert rec.requests == []


def test_query_rendered_into_params() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rec = Recorder(_page([1]))
    q = Query(
        top=10,
        select=("subject", "from"),
        orderby="receivedDateTime desc",
        start=start,
        end=start + timedelta(days=7),
        is_read=False,
    )
    run(_pages(rec.client(), "/me/calendarView", q))
    params = rec.requests[0].url.params
    assert params["$top"] == "10"
    assert params["$select"] == "subject,from"
    assert params["$orderby"] == "receivedDateTime desc"
    assert params["startDateTime"] == "2026-01-01T00:00:00+00:00"
    assert params["endDateTime"] == "2026-01-08T00:00:00+00:00"
    assert params["$filter"] == "isRead eq false"


def test_search_is_quoted_by_client() -> None:
    rec = Recorder(_page([1]))
    run(_pages(rec.client(), "/me/messages", Query(search="from:alice report")))
    assert rec.requests[0].url.params["$search"] == '"from:alice report"'


# --- set_message_read: the only write (ADR-20261029-mail-mark) -----------------

MSG = "AAMk-ab+c_d="


async def _mark(c: GraphClient, *a: Any) -> None:
    async with c:
        await c.set_message_read(*a)


@pytest.mark.parametrize("value", [True, False])
def test_set_message_read_exact_request(value: bool) -> None:
    rec = Recorder(httpx2.Response(200, json={"id": MSG, "subject": "secret subject"}))
    assert run(_mark(rec.client(), MSG, value)) is None  # response body never returned
    (req,) = rec.requests
    assert req.method == "PATCH"
    assert str(req.url) == f"{GRAPH_BASE_URL}/me/messages/AAMk-ab+c_d="
    assert json.loads(req.content) == {"isRead": value}
    assert req.headers["content-type"] == "application/json"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert "prefer" not in req.headers


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "a b",
        "../x",
        "a?b",
        "a/b",
        "?",
        "#",
        "a#b",
        "%2F",
        "a%2Fb",
        "..",
        ".",
        "x" * 513,
        5,
        None,
    ],
)
def test_set_message_read_invalid_id_sends_nothing(bad: Any) -> None:
    rec = Recorder()
    with pytest.raises(GraphError) as exc:
        run(_mark(rec.client(), bad, True))
    assert exc.value.code == "invalid_input"
    assert rec.requests == []


@pytest.mark.parametrize("bad", [1, "true", None])
def test_set_message_read_requires_bool(bad: Any) -> None:
    rec = Recorder()
    with pytest.raises(GraphError):
        run(_mark(rec.client(), MSG, bad))
    assert rec.requests == []


@pytest.mark.parametrize(("status", "code"), [(404, "not_found"), (403, "forbidden")])
def test_set_message_read_error_mapping(status: int, code: str) -> None:
    rec = Recorder(httpx2.Response(status, json={"error": {"message": "secret"}}))
    with pytest.raises(GraphError) as exc:
        run(_mark(rec.client(), MSG, True))
    assert exc.value.code == code
    assert "secret" not in str(exc.value)


def test_set_message_read_retries_only_with_retry_after() -> None:
    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": "2"}),
        httpx2.Response(200, json={}),
    )
    run(_mark(rec.client(), MSG, True))
    assert [r.method for r in rec.requests] == ["PATCH", "PATCH"]
    assert rec.sleeps == [2.0]

    rec = Recorder(httpx2.Response(503))  # no Retry-After -> no retry
    with pytest.raises(GraphError) as exc:
        run(_mark(rec.client(), MSG, True))
    assert exc.value.code == "throttled"
    assert len(rec.requests) == 1 and rec.sleeps == []


def test_client_exposes_no_generic_write_method() -> None:
    public = {n for n in dir(GraphClient) if not n.startswith("_")}
    assert public == {
        "aclose",
        "get",
        "move_message",
        "paginate",
        "paginate_page",
        "set_message_read",
    }


# --- move_message (ADR-20261107-mail-move) ---------------------------------------

FOLDER = "AQMk-folder_1="
NEW = "AAMk-new_1="


async def _move(c: GraphClient, *a: Any) -> str:
    async with c:
        return await c.move_message(*a)


def test_move_message_exact_request_and_returns_only_new_id() -> None:
    rec = Recorder(httpx2.Response(201, json={"id": NEW, "subject": "secret subject"}))
    assert run(_move(rec.client(), MSG, FOLDER)) == NEW
    (req,) = rec.requests
    assert req.method == "POST"
    assert str(req.url) == f"{GRAPH_BASE_URL}/me/messages/{MSG}/move"
    assert json.loads(req.content) == {"destinationId": FOLDER}
    assert req.headers["content-type"] == "application/json"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    ("message_id", "folder_id"),
    [
        ("a/b", FOLDER),
        ("../x", FOLDER),
        ("", FOLDER),
        (MSG, "a/b"),
        (MSG, "a b"),
        (MSG, "x?y"),
        (MSG, ""),
        (MSG, "x" * 513),
        (MSG, None),
        (None, FOLDER),
    ],
)
def test_move_message_invalid_ids_send_nothing(message_id: Any, folder_id: Any) -> None:
    rec = Recorder()
    with pytest.raises(GraphError) as exc:
        run(_move(rec.client(), message_id, folder_id))
    assert exc.value.code == "invalid_input"
    assert rec.requests == []


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(201, json={"subject": "x"}),
        httpx2.Response(201, json={"id": "a/b"}),
        httpx2.Response(201, json={"id": 7}),
        httpx2.Response(201, json=["x"]),
        httpx2.Response(201, content=b"not json"),
    ],
)
def test_move_message_bad_new_id_is_graph_error(response: httpx2.Response) -> None:
    rec = Recorder(response)
    with pytest.raises(GraphError) as exc:
        run(_move(rec.client(), MSG, FOLDER))
    assert exc.value.code == "graph_error"
    assert "a/b" not in str(exc.value)


@pytest.mark.parametrize(("status", "code"), [(404, "not_found"), (403, "forbidden")])
def test_move_message_error_mapping(status: int, code: str) -> None:
    rec = Recorder(httpx2.Response(status, json={"error": {"message": "secret"}}))
    with pytest.raises(GraphError) as exc:
        run(_move(rec.client(), MSG, FOLDER))
    assert exc.value.code == code
    assert "secret" not in str(exc.value)


def test_move_message_retries_only_429_with_retry_after() -> None:
    rec = Recorder(
        httpx2.Response(429, headers={"Retry-After": "2"}),
        httpx2.Response(201, json={"id": NEW}),
    )
    assert run(_move(rec.client(), MSG, FOLDER)) == NEW
    assert [r.method for r in rec.requests] == ["POST", "POST"]
    assert rec.sleeps == [2.0]

    for first in (
        httpx2.Response(429),  # no Retry-After
        httpx2.Response(503, headers={"Retry-After": "1"}),  # may have been processed
    ):
        rec = Recorder(first)
        with pytest.raises(GraphError) as exc:
            run(_move(rec.client(), MSG, FOLDER))
        assert exc.value.code == "throttled"
        assert len(rec.requests) == 1 and rec.sleeps == []


def test_move_message_transport_error_not_retried() -> None:
    calls: list[int] = []

    def boom(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        raise httpx2.ReadTimeout("t", request=request)

    rec = Recorder(boom)
    with pytest.raises(GraphError) as exc:
        run(_move(rec.client(), MSG, FOLDER))
    assert exc.value.code == "timeout"
    assert len(calls) == 1


# --- Query display_name (folder lookup) -----------------------------------------


def test_query_display_name_renders_escaped_filter() -> None:
    params = Query(top=2, display_name="Receipts 2026").to_params()
    assert params["$filter"] == "displayName eq 'Receipts 2026'"


@pytest.mark.parametrize(
    "bad", ["", " ole", "ole ", "o'le", "a/b", "x" * 65, "ole\n", "ölé", 5, "a,b"]
)
def test_query_display_name_validated(bad: Any) -> None:
    with pytest.raises(GraphError):
        Query(display_name=bad)


@pytest.mark.parametrize(
    "extra",
    [
        {"search": "x"},
        {"is_read": True},
        {"received_before": datetime(2026, 1, 1, tzinfo=UTC)},
    ],
)
def test_query_display_name_not_combinable(extra: dict[str, Any]) -> None:
    with pytest.raises(GraphError):
        Query(display_name="ole", **extra)


def test_query_display_name_quote_escaping_is_defensive(monkeypatch: pytest.MonkeyPatch) -> None:
    import re

    import hoot.graph.query as q

    monkeypatch.setattr(q, "MAIL_FOLDER_NAME_RE", re.compile(r".+"))
    assert Query(display_name="o'le").to_params()["$filter"] == "displayName eq 'o''le'"


# --- transport write guard (production enforcement) ----------------------------

WRITE_URL = f"{GRAPH_BASE_URL}/me/messages/AAMk-ab+c_d="


@pytest.mark.parametrize("value", [True, False])
def test_guard_allows_exact_mark_patch(value: bool) -> None:
    check_request("PATCH", WRITE_URL, json.dumps({"isRead": value}).encode())


MOVE_URL = f"{GRAPH_BASE_URL}/me/messages/AAMk-ab+c_d=/move"


def test_guard_allows_exact_move_post() -> None:
    check_request("POST", MOVE_URL, json.dumps({"destinationId": "AQMk-f_1="}).encode())


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        *[(m, MOVE_URL, b'{"destinationId": "f1"}') for m in ("PATCH", "PUT", "DELETE", "post")],
        ("POST", f"{GRAPH_BASE_URL}/me/messages/abc/copy", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/messages/abc", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/messages/abc/move/x", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/messages/a%2Fb/move", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/messages/a/b/move", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/messages//move", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/mailFolders/abc/move", b'{"destinationId": "f1"}'),
        (
            "POST",
            f"{GRAPH_BASE_URL}/me/mailFolders/abc/messages/x/move",
            b'{"destinationId": "f1"}',
        ),
        ("POST", f"{GRAPH_BASE_URL}/me/messages/abc/move?x=1", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/messages/abc/move#f", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/users/u/messages/abc/move", b'{"destinationId": "f1"}'),
        (
            "POST",
            "https://graph.microsoft.com/beta/me/messages/abc/move",
            b'{"destinationId": "f1"}',
        ),
        ("POST", "https://evil.example/v1.0/me/messages/abc/move", b'{"destinationId": "f1"}'),
        ("POST", f"{GRAPH_BASE_URL}/me/sendMail", b'{"destinationId": "f1"}'),
        ("POST", MOVE_URL, b'{"destinationId": "f1", "x": 1}'),
        ("POST", MOVE_URL, b'{"destinationId": "f1", "destinationId": "f2"}'),
        ("POST", MOVE_URL, b'{"destinationId": "deleteditems/x"}'),
        ("POST", MOVE_URL, b'{"destinationId": "a b"}'),
        ("POST", MOVE_URL, b'{"destinationId": ""}'),
        ("POST", MOVE_URL, b'{"destinationId": 1}'),
        ("POST", MOVE_URL, b'{"destinationId": null}'),
        ("POST", MOVE_URL, b'{"destinationId": ["f1"]}'),
        ("POST", MOVE_URL, b'{"DestinationId": "f1"}'),
        ("POST", MOVE_URL, b'{"isRead": true}'),
        ("POST", MOVE_URL, b"{}"),
        ("POST", MOVE_URL, b""),
        ("POST", MOVE_URL, b"not json"),
        ("POST", MOVE_URL, json.dumps({"destinationId": "x" * 513}).encode()),
        ("PATCH", MOVE_URL, b'{"isRead": true}'),
        ("PATCH", WRITE_URL, b'{"isRead": true, "isRead": false}'),
    ],
)
def test_guard_rejects_move_variants(method: str, url: str, body: bytes) -> None:
    with pytest.raises(WriteGuardError):
        check_request(method, url, body)


def test_guard_move_body_id_length_follows_max_id_length() -> None:
    from hoot.graph.validation import MAX_ID_LENGTH

    check_request("POST", MOVE_URL, json.dumps({"destinationId": "a" * MAX_ID_LENGTH}).encode())
    too_long = json.dumps({"destinationId": "a" * (MAX_ID_LENGTH + 1)}).encode()
    with pytest.raises(WriteGuardError):
        check_request("POST", MOVE_URL, too_long)


def test_guard_allows_graph_get() -> None:
    check_request("GET", f"{GRAPH_BASE_URL}/me/messages?%24top=5", b"")


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        *[(m, WRITE_URL, b'{"isRead": true}') for m in ("POST", "PUT", "DELETE", "patch", "HEAD")],
        ("PATCH", f"{GRAPH_BASE_URL}/me/messages", b'{"isRead": true}'),
        ("PATCH", f"{GRAPH_BASE_URL}/me/events/abc", b'{"isRead": true}'),
        ("PATCH", f"{GRAPH_BASE_URL}/me/messages/abc/move", b'{"isRead": true}'),
        ("PATCH", f"{GRAPH_BASE_URL}/me/messages/a%2Fb", b'{"isRead": true}'),
        ("PATCH", f"{GRAPH_BASE_URL}/me/messages/abc?x=1", b'{"isRead": true}'),
        ("PATCH", f"{GRAPH_BASE_URL}/me/messages/abc#f", b'{"isRead": true}'),
        ("PATCH", "https://graph.microsoft.com/beta/me/messages/abc", b'{"isRead": true}'),
        ("PATCH", "https://evil.example/v1.0/me/messages/abc", b'{"isRead": true}'),
        ("PATCH", WRITE_URL, b'{"isRead": true, "subject": "x"}'),
        ("PATCH", WRITE_URL, b'{"isRead": 1}'),
        ("PATCH", WRITE_URL, b'{"isRead": "true"}'),
        ("PATCH", WRITE_URL, b'{"flag": {}}'),
        ("PATCH", WRITE_URL, b"{}"),
        ("PATCH", WRITE_URL, b"[]"),
        ("PATCH", WRITE_URL, b""),
        ("PATCH", WRITE_URL, b"not json"),
        ("GET", "https://evil.example/v1.0/me", b""),
        ("GET", f"{GRAPH_BASE_URL}/me", b"x"),
    ],
)
def test_guard_rejects(method: str, url: str, body: bytes) -> None:
    with pytest.raises(WriteGuardError) as exc:
        check_request(method, url, body)
    assert exc.value.code == "invalid_input"


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("POST", "/me/sendMail", {"json": {"message": {}}}),
        ("DELETE", "/me/messages/abc", {}),
        ("PUT", "/me/messages/abc", {"json": {"isRead": True}}),
        ("PATCH", "/me/messages/abc", {"json": {"isRead": True, "importance": "high"}}),
        ("PATCH", "/me/messages/abc", {"json": {"isRead": True}, "params": {"x": "1"}}),
        ("PATCH", "/me/mailFolders/abc", {"json": {"isRead": True}}),
        ("POST", "/me/messages/abc/move", {"json": {"destinationId": "f1", "x": 1}}),
        ("POST", "/me/messages/abc/move", {"json": {"destinationId": "f1"}, "params": {"x": "1"}}),
        ("POST", "/me/messages/abc/copy", {"json": {"destinationId": "f1"}}),
        ("POST", "/me/mailFolders", {"json": {"displayName": "ole"}}),
    ],
)
def test_guard_blocks_before_sending_even_via_raw_http_client(
    method: str, path: str, kwargs: dict[str, Any]
) -> None:
    rec = Recorder()

    async def go() -> None:
        async with rec.client() as c:
            await c._http.request(method, GRAPH_BASE_URL + path, **kwargs)

    with pytest.raises(WriteGuardError):
        run(go())
    assert rec.requests == []  # never reached the (mock) network transport


async def _chunks(total: int, size: int = 1024 * 1024) -> Any:
    sent = 0
    while sent < total:
        yield b" " * min(size, total - sent)
        sent += size


def test_response_size_capped() -> None:
    from hoot.graph.limits import MAX_RESPONSE_BYTES

    big = MAX_RESPONSE_BYTES + 1
    rec = Recorder(
        httpx2.Response(200, content=b" " * big),
        httpx2.Response(200, content=_chunks(big)),
        httpx2.Response(200, json={"id": "me"}),
    )
    for _ in range(2):
        with pytest.raises(GraphError) as ei:
            run(_get(rec.client(), "/me"))
        assert ei.value.code == "graph_error"
    assert run(_get(rec.client(), "/me")) == {"id": "me"}
