"""Response-size cap shared by the Graph and Google clients (#42 review).

:class:`CappedTransport` wraps the real transport: a declared ``Content-Length``
over :data:`MAX_RESPONSE_BYTES` is refused before the body is read, and the body
stream itself stops with :class:`ResponseTooLarge` once more than the cap has
arrived (chunked responses without a length). The clients map that to
``graph_error``. The count is of bytes on the wire; Graph and Google JSON is
not expected to be compressed beyond a small factor, and the cap is far above
any legitimate page. Nothing from the body is logged.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Final

import httpx2

MAX_RESPONSE_BYTES: Final = 10 * 1024 * 1024  # 10 MiB


class ResponseTooLarge(Exception):
    """The response body exceeded the cap (mapped to ``graph_error`` by the clients)."""


class _CappedStream(httpx2.AsyncByteStream):
    def __init__(self, inner: httpx2.AsyncByteStream, limit: int) -> None:
        self._inner = inner
        self._limit = limit

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self._inner:
            size += len(chunk)
            if size > self._limit:
                raise ResponseTooLarge
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class CappedTransport(httpx2.AsyncBaseTransport):
    """Transport wrapper enforcing ``limit`` bytes per response body."""

    def __init__(self, inner: httpx2.AsyncBaseTransport, limit: int = MAX_RESPONSE_BYTES) -> None:
        self._inner = inner
        self._limit = limit

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self._inner.handle_async_request(request)
        declared = response.headers.get("content-length", "").strip()
        if declared.isdigit() and int(declared) > self._limit:
            await response.aclose()
            raise ResponseTooLarge
        stream = response.stream
        if not isinstance(stream, httpx2.AsyncByteStream):  # pragma: no cover - async only
            await response.aclose()
            raise ResponseTooLarge
        return httpx2.Response(
            status_code=response.status_code,
            headers=response.headers,
            stream=_CappedStream(stream, self._limit),
            extensions=response.extensions,
            request=request,
        )

    async def aclose(self) -> None:
        await self._inner.aclose()
