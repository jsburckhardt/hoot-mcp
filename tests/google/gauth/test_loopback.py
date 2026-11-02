"""Loopback listener: 127.0.0.1 ephemeral, GET / only, Host check, single use, timeout."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Coroutine
from typing import Any

import pytest

from hoot.google.loopback import HOST, Listener

from .fakes import http_get


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def test_binds_loopback_ephemeral_port() -> None:
    async def main() -> tuple[str, int, str]:
        async with Listener("s") as lst:
            assert lst._server is not None
            host, port = lst._server.server_address[:2]
            return str(host), int(port), lst.redirect_uri

    host, port, uri = run(main())
    assert host == HOST == "127.0.0.1"
    assert port > 0
    assert uri == f"http://127.0.0.1:{port}/"


def test_accepts_first_valid_get_and_is_single_use() -> None:
    async def main() -> tuple[str, str, str, str]:
        async with Listener("s") as lst:
            first = await asyncio.to_thread(http_get, lst.port, "/?state=s&code=c")
            raw = await lst.wait(5)
            try:
                second = await asyncio.to_thread(http_get, lst.port, "/?state=s&code=other")
            except OSError:
                second = "refused"
            return first, raw, second, await lst.wait(1)

    first, raw, second, again = run(main())
    assert first.startswith("HTTP/1.0 200")
    assert raw == "/?state=s&code=c"
    assert " 200 " not in second  # refused, reset or 404: never a second result
    assert again == raw  # the result never changes once set


@pytest.mark.parametrize(
    ("target", "host", "method"),
    [
        ("/?state=s&code=c", "localhost:{port}", "GET"),  # wrong Host name
        ("/?state=s&code=c", "127.0.0.1:1", "GET"),  # wrong Host port
        ("/?state=s&code=c", "evil.example.com", "GET"),  # DNS rebinding
        ("/callback?state=s&code=c", None, "GET"),  # wrong path
        ("/favicon.ico", None, "GET"),
        ("/", None, "GET"),  # no query: not a redirect
        ("/?state=s&code=c", None, "POST"),
        ("/?state=s&code=c", None, "HEAD"),
        ("http://127.0.0.1/?state=s&code=c", None, "GET"),  # absolute-form target
        ("/?code=c", None, "GET"),  # no state
        ("/?state=x&code=c", None, "GET"),  # wrong state
        ("/?state=&code=c", None, "GET"),  # empty state
        ("/?state=s&state=s&code=c", None, "GET"),  # duplicate state
        ("/?state=ss&code=c", None, "GET"),  # prefix match is not a match
    ],
)
def test_rejects_wrong_requests_without_consuming(
    target: str, host: str | None, method: str
) -> None:
    async def main() -> tuple[str, str]:
        async with Listener("s") as lst:
            h = host.format(port=lst.port) if host else None
            status = await asyncio.to_thread(http_get, lst.port, target, host=h, method=method)
            # the listener still accepts the real redirect afterwards
            await asyncio.to_thread(http_get, lst.port, "/?state=s&code=ok")
            return status, await lst.wait(5)

    status, raw = run(main())
    assert " 404 " in status or status.endswith(" 404")
    assert raw == "/?state=s&code=ok"


def test_stray_request_does_not_consume_listener() -> None:
    async def main() -> tuple[str, bool, str]:
        async with Listener("s") as lst:
            stray = await asyncio.to_thread(http_get, lst.port, "/?state=forged&code=evil")
            pending = True
            try:
                await lst.wait(0.3)
                pending = False
            except TimeoutError:
                pass
            await asyncio.to_thread(http_get, lst.port, "/?state=s&code=real")
            return stray, pending, await lst.wait(5)

    stray, pending, raw = run(main())
    assert " 404" in stray
    assert pending  # the stray request ended nothing
    assert raw == "/?state=s&code=real"


def test_error_page_reflects_nothing() -> None:
    async def main() -> bytes:
        async with Listener("s") as lst:

            def req() -> bytes:
                with socket.create_connection(("127.0.0.1", lst.port), timeout=5) as sock:
                    sock.sendall(b"BREW /<script>x</script> HTTP/1.1\r\nHost: a\r\n\r\n")
                    data = b""
                    while chunk := sock.recv(4096):
                        data += chunk
                return data

            return await asyncio.to_thread(req)

    data = run(main())
    assert b"<script>" not in data and b"BREW" not in data


def test_timeout_raises() -> None:
    async def main() -> None:
        async with Listener("s") as lst:
            await lst.wait(0.2)

    with pytest.raises(TimeoutError):
        run(main())


def test_closed_after_exit() -> None:
    async def main() -> int:
        async with Listener("s") as lst:
            return lst.port

    port = run(main())
    with pytest.raises(OSError):
        http_get(port, "/?state=s&code=c")


def test_no_request_logging(capsys: pytest.CaptureFixture[str]) -> None:
    async def main() -> None:
        async with Listener("s") as lst:
            await asyncio.to_thread(http_get, lst.port, "/?state=s&code=SECRETCODE")
            await lst.wait(5)

    run(main())
    captured = capsys.readouterr()
    assert "SECRETCODE" not in captured.out + captured.err
