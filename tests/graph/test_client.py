from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

import httpx2
import pytest

from hoot.graph import GRAPH_BASE_URL, GraphClient, GraphError
from hoot.graph.client import is_allowed_next_link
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

    def client(self, tz: str = "Australia/Sydney") -> GraphClient:
        return GraphClient(
            _token, tz, transport=httpx2.MockTransport(self.handler), sleep=self.sleep
        )


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def _get(c: GraphClient, path: str, **kw: Any) -> dict[str, Any]:
    async with c:
        return await c.get(path, **kw)


async def _pages(c: GraphClient, path: str, **kw: Any) -> list[dict[str, Any]]:
    async with c:
        return await c.paginate(path, **kw)


def test_get_sends_auth_prefer_and_base_url() -> None:
    rec = Recorder(httpx2.Response(200, json={"id": "1"}))
    data = run(_get(rec.client(), "/me/messages", params={"$top": 5}, body_text=True))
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
        (400, "graph_error"),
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


def test_bad_timezone_rejected() -> None:
    with pytest.raises(GraphError):
        GraphClient(_token, 'UTC", x="y')


def _page(items: list[int], next_link: str | None = None) -> httpx2.Response:
    body: dict[str, Any] = {"value": [{"n": i} for i in items]}
    if next_link:
        body["@odata.nextLink"] = next_link
    return httpx2.Response(200, json=body)


def test_paginate_follows_next_link_and_limits() -> None:
    nxt = f"{GRAPH_BASE_URL}/me/messages?$skiptoken=abc"
    rec = Recorder(_page([1, 2], nxt), _page([3, 4], nxt))
    items = run(_pages(rec.client(), "/me/messages", params={"$top": 2}, limit=3))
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
    ],
)
def test_next_link_allowlist(link: object, ok: bool) -> None:
    assert is_allowed_next_link(link) is ok


def test_client_never_logs_urls_or_tokens(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    root = logging.getLogger()
    saved = {n: logging.getLogger(n).level for n in QUIET_LOGGERS}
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
    run(_pages(rec.client(), "/me/messages", params={"$search": '"secretterm"'}))
    rec2 = Recorder(httpx2.Response(404, json={"error": "secretterm"}))
    with pytest.raises(GraphError):
        run(_get(rec2.client(), "/me/messages/secretterm"))
