"""Async Microsoft Graph HTTP client (CC-graph-client).

Only ``https://graph.microsoft.com/v1.0`` is ever contacted. Errors are mapped to
fixed codes; response bodies, URLs and tokens are never logged or raised.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import httpx2

from hoot.graph.errors import ErrorCode, GraphError

GRAPH_HOST: Final = "graph.microsoft.com"
GRAPH_BASE_URL: Final = f"https://{GRAPH_HOST}/v1.0"
GRAPH_PATH_PREFIX: Final = "/v1.0/"
DEFAULT_TIMEOUT_S: Final = 10.0
MAX_RETRIES: Final = 3
MAX_RETRY_AFTER_S: Final = 30.0
DEFAULT_RETRY_AFTER_S: Final = 1.0
MAX_LIMIT: Final = 100
DEFAULT_MAX_PAGES: Final = 10

ParamValue = str | int | bool
Params = Mapping[str, ParamValue]
TokenProvider = Callable[[], Awaitable[str]]
Sleep = Callable[[float], Awaitable[None]]

_log = logging.getLogger(__name__)


def _request_id(response: httpx2.Response) -> str | None:
    value = response.headers.get("request-id") or response.headers.get("client-request-id")
    if value is None:
        return None
    # Request IDs are GUIDs; keep anything else out of messages.
    cleaned = "".join(ch for ch in value if ch.isalnum() or ch == "-")[:64]
    return cleaned or None


def _retry_after(response: httpx2.Response) -> float:
    raw = response.headers.get("retry-after")
    delay = DEFAULT_RETRY_AFTER_S
    if raw:
        raw = raw.strip()
        try:
            delay = float(raw)
        except ValueError:
            try:
                when = parsedate_to_datetime(raw)
                delay = (when - datetime.now(UTC)).total_seconds()
            except (TypeError, ValueError):
                delay = DEFAULT_RETRY_AFTER_S
    if delay != delay:  # NaN
        delay = DEFAULT_RETRY_AFTER_S
    return min(max(delay, 0.0), MAX_RETRY_AFTER_S)


def _status_code_error(status: int) -> ErrorCode:
    if status == 401:
        return "auth_required"
    if status == 403:
        return "forbidden"
    if status == 404:
        return "not_found"
    if status in (429, 503):
        return "throttled"
    return "graph_error"


def _check_path(path: str) -> str:
    if (
        not isinstance(path, str)
        or not path.startswith("/")
        or path.startswith("//")
        or any(ch in path for ch in "?#\\")
        or "%2e" in path.lower()
        or any(seg in (".", "..") for seg in path.split("/"))
        or any(ord(ch) < 0x21 or ord(ch) > 0x7E for ch in path)
    ):
        raise GraphError("invalid_input")
    return path


def is_allowed_next_link(link: object) -> bool:
    """Return True only for absolute https Graph v1.0 URLs."""
    if not isinstance(link, str):
        return False
    try:
        url = httpx2.URL(link)
    except (httpx2.InvalidURL, TypeError, ValueError):
        return False
    return (
        url.scheme == "https"
        and url.host == GRAPH_HOST
        and url.port is None
        and not url.userinfo
        and url.path.startswith(GRAPH_PATH_PREFIX)
        and ".." not in url.path.split("/")
    )


class GraphClient:
    """Minimal async Graph client: GET with paging, bounded retries and error mapping."""

    def __init__(
        self,
        token_provider: TokenProvider,
        timezone: str,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        sleep: Sleep = asyncio.sleep,
        timeout: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        if not timezone or '"' in timezone or any(ord(c) < 0x20 for c in timezone):
            raise GraphError("invalid_input")
        self._token_provider = token_provider
        self._timezone = timezone
        self._sleep = sleep
        self._http = httpx2.AsyncClient(
            transport=transport,
            timeout=httpx2.Timeout(timeout),
            follow_redirects=False,
            trust_env=False,
            headers={"Accept": "application/json"},
        )

    async def __aenter__(self) -> GraphClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    def _prefer(self, body_text: bool) -> str:
        prefer = f'outlook.timezone="{self._timezone}"'
        if body_text:
            prefer += ', outlook.body-content-type="text"'
        return prefer

    async def _request(self, url: str, params: Params | None, *, body_text: bool) -> dict[str, Any]:
        token = await self._token_provider()
        headers = {
            "Authorization": f"Bearer {token}",
            "Prefer": self._prefer(body_text),
        }
        attempt = 0
        while True:
            try:
                response = await self._http.get(
                    url, params=dict(params) if params else None, headers=headers
                )
            except httpx2.TimeoutException:
                _log.warning("graph request timed out")
                raise GraphError("timeout") from None
            except httpx2.HTTPError:
                _log.warning("graph request failed (transport error)")
                raise GraphError("graph_error") from None

            status = response.status_code
            if status in (429, 503) and attempt < MAX_RETRIES:
                delay = _retry_after(response)
                attempt += 1
                _log.info("graph throttled (status %d), retry %d in %.1fs", status, attempt, delay)
                await response.aclose()
                await self._sleep(delay)
                continue

            request_id = _request_id(response)
            if not 200 <= status < 300:
                code = _status_code_error(status)
                _log.warning(
                    "graph error status=%d code=%s request_id=%s", status, code, request_id
                )
                await response.aclose()
                raise GraphError(code, request_id)
            try:
                data = response.json()
            except ValueError:
                raise GraphError("graph_error", request_id) from None
            if not isinstance(data, dict):
                raise GraphError("graph_error", request_id)
            return data

    async def get(
        self, path: str, params: Params | None = None, *, body_text: bool = False
    ) -> dict[str, Any]:
        """GET ``GRAPH_BASE_URL + path``. Path segments must already be validated/encoded."""
        return await self._request(GRAPH_BASE_URL + _check_path(path), params, body_text=body_text)

    async def paginate(
        self,
        path: str,
        params: Params | None = None,
        limit: int = MAX_LIMIT,
        max_pages: int = DEFAULT_MAX_PAGES,
        *,
        body_text: bool = False,
    ) -> list[dict[str, Any]]:
        """Collect up to ``limit`` (<= 100) items from ``value`` across at most ``max_pages``."""
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= MAX_LIMIT
            or isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
        ):
            raise GraphError("invalid_input")
        items: list[dict[str, Any]] = []
        url: str = GRAPH_BASE_URL + _check_path(path)
        page_params: Params | None = params
        for _ in range(max_pages):
            page = await self._request(url, page_params, body_text=body_text)
            value = page.get("value")
            if not isinstance(value, list):
                raise GraphError("graph_error")
            items.extend(v for v in value if isinstance(v, dict))
            if len(items) >= limit:
                return items[:limit]
            next_link = page.get("@odata.nextLink")
            if next_link is None:
                break
            if not is_allowed_next_link(next_link):
                _log.warning("ignoring disallowed @odata.nextLink")
                break
            url = next_link
            page_params = None  # nextLink already carries the query
        return items
