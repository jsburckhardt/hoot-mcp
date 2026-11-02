from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

import httpx2

from hoot.google import GoogleClient

TOKEN = "ya29.fake-token-value"  # noqa: S105
Handler = Callable[[httpx2.Request], httpx2.Response]


async def token() -> str:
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

    def client(self, **kw: Any) -> GoogleClient:
        return GoogleClient(
            token, transport=httpx2.MockTransport(self.handler), sleep=self.sleep, **kw
        )


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)
