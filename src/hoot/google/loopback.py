"""One-shot loopback listener for the Google OAuth redirect (CC-google-auth).

Bound to ``127.0.0.1`` on an ephemeral port only. Accepts exactly ``GET /``
with a query holding exactly one ``state`` that matches the expected value
(constant-time compare) and ``Host: 127.0.0.1:<port>``; everything else gets a
fixed 404 page and the listener keeps listening, so a stray or forged request
cannot consume it. The first accepted request is the result (single use): the
listener stops serving at once. Nothing from the request is reflected or logged.
Full validation of ``state``/``code`` happens in :func:`hoot.google.oauth.parse_redirect`.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import TracebackType
from typing import Final, cast
from urllib.parse import parse_qsl, urlsplit

HOST: Final = "127.0.0.1"
MAX_REQUEST_LINE: Final = 8192
_DONE_PAGE: Final = (
    b"<!doctype html><html><head><meta charset=utf-8><title>hoot</title></head>"
    b"<body><p>hoot: sign-in response received. You can close this tab and return "
    b"to the terminal.</p></body></html>"
)
_NOT_FOUND: Final = b"Not found"


class _Server(HTTPServer):
    allow_reuse_address = False
    # Set by the Listener; read by the handler.
    expected_host: str = ""
    expected_state: bytes = b""
    deliver: object = None
    done: bool = False


def _state_matches(query: str, expected: bytes) -> bool:
    """Exactly one ``state`` parameter, equal (constant time) to ``expected``."""
    if not expected:
        return False
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return False
    states = [value for key, value in pairs if key == "state"]
    if len(states) != 1:
        return False
    return hmac.compare_digest(states[0].encode("utf-8", "surrogateescape"), expected)


class _Handler(BaseHTTPRequestHandler):
    timeout = 5  # per-connection socket timeout: a stalled client cannot hold the port
    protocol_version = "HTTP/1.0"
    server_version = "hoot"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        """No request logging: the query carries the authorization code."""

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        """No request logging."""

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Fixed 404 body for every error (unknown method, bad request line, ...)."""
        self._respond(404, _NOT_FOUND, "text/plain; charset=utf-8")

    def _respond(self, status: int, body: bytes, ctype: str) -> None:
        try:
            self.send_response_only(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except OSError:
            pass
        self.close_connection = True

    def do_GET(self) -> None:
        server = cast(_Server, self.server)
        target = self.path
        parts = urlsplit(target)
        hosts = self.headers.get_all("Host") or []
        if (
            server.done
            or len(target) > MAX_REQUEST_LINE
            or not target.startswith("/?")
            or parts.path != "/"
            or hosts != [server.expected_host]
            or not _state_matches(parts.query, server.expected_state)
        ):
            self._respond(404, _NOT_FOUND, "text/plain; charset=utf-8")
            return
        server.done = True
        self._respond(200, _DONE_PAGE, "text/html; charset=utf-8")
        deliver = server.deliver
        if callable(deliver):
            deliver(target)


class Listener:
    """Async context manager: ``async with Listener(state) as l: raw = await l.wait(300)``.

    ``raw`` is the request target (``/?state=...&code=...``) of the first
    accepted request whose single ``state`` equals ``state``. ``wait`` raises
    ``TimeoutError`` after ``timeout`` s.
    """

    def __init__(self, state: str) -> None:
        self._state = state.encode("utf-8")
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self._future: asyncio.Future[str] | None = None
        self.port = 0

    @property
    def redirect_uri(self) -> str:
        return f"http://{HOST}:{self.port}/"

    def offer(self, raw: str) -> None:
        """Deliver a result from another source (paste); first result wins."""
        future = self._future
        if future is None:
            return
        loop = future.get_loop()

        def _set() -> None:
            if not future.done():
                future.set_result(raw)

        with contextlib.suppress(RuntimeError):  # loop closed: login already over
            loop.call_soon_threadsafe(_set)

    async def __aenter__(self) -> Listener:
        self._future = asyncio.get_running_loop().create_future()
        server = _Server((HOST, 0), _Handler)
        self.port = int(server.server_address[1])
        server.expected_host = f"{HOST}:{self.port}"
        server.expected_state = self._state
        server.deliver = self._from_server
        self._server = server
        self._thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True
        )
        self._thread.start()
        return self

    def _from_server(self, raw: str) -> None:
        self.offer(raw)
        server = self._server
        if server is not None:  # stop serving (and listening) after the single accepted request

            def _stop() -> None:
                server.shutdown()
                server.server_close()

            threading.Thread(target=_stop, daemon=True).start()

    async def wait(self, timeout: float) -> str:
        if self._future is None:
            raise RuntimeError("listener not started")
        async with asyncio.timeout(timeout):
            return await asyncio.shield(self._future)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.done = True
            await asyncio.to_thread(server.shutdown)
            server.server_close()
        if self._future is not None and not self._future.done():
            self._future.cancel()
