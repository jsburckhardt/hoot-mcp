"""Async Microsoft Graph HTTP client (CC-graph-client).

Only ``https://graph.microsoft.com/v1.0`` is ever contacted. Errors are mapped to
fixed codes; response bodies, URLs and tokens are never logged or raised.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import httpx2

from hoot.graph.errors import ErrorCode, GraphError
from hoot.graph.query import Query
from hoot.graph.validation import validate_id

GRAPH_HOST: Final = "graph.microsoft.com"
GRAPH_BASE_URL: Final = f"https://{GRAPH_HOST}/v1.0"
GRAPH_PATH_PREFIX: Final = "/v1.0/"
DEFAULT_TIMEOUT_S: Final = 10.0
MAX_RETRIES: Final = 3
MAX_RETRY_AFTER_S: Final = 30.0
DEFAULT_RETRY_AFTER_S: Final = 1.0
MAX_LIMIT: Final = 100
DEFAULT_MAX_PAGES: Final = 10
DEFAULT_DEADLINE_S: Final = 60.0
_TIMEZONE_RE: Final = re.compile(r"[A-Za-z0-9_+\-/]{1,64}")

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
    if not math.isfinite(delay):
        delay = DEFAULT_RETRY_AFTER_S
    return min(max(delay, 0.0), MAX_RETRY_AFTER_S)


def _status_code_error(status: int) -> ErrorCode:
    if status == 400:
        return "invalid_input"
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
        and "%2e" not in url.raw_path.decode("ascii", "replace").lower()
        and not any(seg in (".", "..") for seg in url.path.split("/"))
    )


class GraphClient:
    """Minimal async Graph client: GET with paging, one typed PATCH, bounded retries."""

    def __init__(
        self,
        token_provider: TokenProvider,
        timezone: str,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        sleep: Sleep = asyncio.sleep,
        timeout: float = DEFAULT_TIMEOUT_S,
        deadline: float = DEFAULT_DEADLINE_S,
    ) -> None:
        if not isinstance(timezone, str) or _TIMEZONE_RE.fullmatch(timezone) is None:
            raise GraphError("invalid_input")
        if not deadline > 0:
            raise GraphError("invalid_input")
        self._deadline = deadline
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

    async def _token(self) -> str:
        try:
            token = await self._token_provider()
        except Exception:
            _log.warning("token provider failed")
            raise GraphError("auth_required") from None
        if not isinstance(token, str) or not token:
            raise GraphError("auth_required")
        return token

    async def _send(
        self, url: str, params: dict[str, str] | None, *, body_text: bool, is_read: bool | None
    ) -> httpx2.Response:
        """One HTTP attempt. ``is_read`` None -> GET; bool -> the mark-read PATCH.

        The PATCH body is built here from a bool and nothing else (ADR-20261029-mail-mark).
        """
        headers = {"Authorization": f"Bearer {await self._token()}"}
        if is_read is None:
            headers["Prefer"] = self._prefer(body_text)
            return await self._http.get(url, params=params, headers=headers)
        return await self._http.patch(url, json={"isRead": is_read}, headers=headers)

    async def _request(
        self,
        url: str,
        params: dict[str, str] | None,
        *,
        body_text: bool,
        is_read: bool | None = None,
    ) -> dict[str, Any]:
        attempt = 0
        while True:
            # Token fetched per attempt so a refreshed token is used after throttling waits.
            try:
                response = await self._send(url, params, body_text=body_text, is_read=is_read)
            except httpx2.TimeoutException:
                _log.warning("graph request timed out")
                raise GraphError("timeout") from None
            except httpx2.HTTPError:
                _log.warning("graph request failed (transport error)")
                raise GraphError("graph_error") from None

            status = response.status_code
            # PATCH {"isRead": b} is idempotent, but retry it only when Graph says when.
            retryable = is_read is None or "retry-after" in response.headers
            if status in (429, 503) and retryable and attempt < MAX_RETRIES:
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
            if is_read is not None:
                await response.aclose()  # the updated message is never read or returned
                return {}
            try:
                data = response.json()
            except ValueError:
                raise GraphError("graph_error", request_id) from None
            if not isinstance(data, dict):
                raise GraphError("graph_error", request_id)
            return data

    async def get(
        self, path: str, query: Query | None = None, *, body_text: bool = False
    ) -> dict[str, Any]:
        """GET ``GRAPH_BASE_URL + path``. Path segments must already be validated/encoded."""
        url = GRAPH_BASE_URL + _check_path(path)
        params = _params(query)
        try:
            async with asyncio.timeout(self._deadline):
                return await self._request(url, params, body_text=body_text)
        except TimeoutError:
            _log.warning("graph call exceeded deadline")
            raise GraphError("timeout") from None

    async def set_message_read(self, message_id: str, is_read: bool) -> None:
        """PATCH ``/me/messages/{id}`` with body exactly ``{"isRead": is_read}``.

        The only non-GET request hoot can send (ADR-20261029-mail-mark). ``message_id``
        is validated/encoded here; the response body is discarded unread.
        """
        if not isinstance(is_read, bool):
            raise GraphError("invalid_input")
        url = GRAPH_BASE_URL + _check_path(f"/me/messages/{validate_id(message_id)}")
        try:
            async with asyncio.timeout(self._deadline):
                await self._request(url, None, body_text=False, is_read=is_read)
        except TimeoutError:
            _log.warning("graph call exceeded deadline")
            raise GraphError("timeout") from None

    async def paginate(
        self,
        path: str,
        query: Query | None = None,
        limit: int = MAX_LIMIT,
        max_pages: int = DEFAULT_MAX_PAGES,
        *,
        body_text: bool = False,
    ) -> list[dict[str, Any]]:
        """Collect up to ``limit`` (<= 100) items from ``value`` across at most ``max_pages``."""
        items, _ = await self.paginate_page(path, query, limit, max_pages, body_text=body_text)
        return items

    async def paginate_page(
        self,
        path: str,
        query: Query | None = None,
        limit: int = MAX_LIMIT,
        max_pages: int = DEFAULT_MAX_PAGES,
        *,
        body_text: bool = False,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Like :meth:`paginate`, also returning ``truncated``.

        ``truncated`` is True when more items may exist beyond those returned: the
        page held more than ``limit`` items, ``limit`` was reached with an
        ``@odata.nextLink`` pending, ``max_pages`` was exhausted with a nextLink
        pending, or a disallowed nextLink stopped paging. Exactly ``limit`` items
        with no nextLink is NOT truncated.
        """
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= MAX_LIMIT
            or isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
        ):
            raise GraphError("invalid_input")
        url = GRAPH_BASE_URL + _check_path(path)
        params = _params(query)
        try:
            async with asyncio.timeout(self._deadline):
                return await self._paginate(url, params, limit, max_pages, body_text=body_text)
        except TimeoutError:
            _log.warning("graph call exceeded deadline")
            raise GraphError("timeout") from None

    async def _paginate(
        self,
        url: str,
        params: dict[str, str] | None,
        limit: int,
        max_pages: int,
        *,
        body_text: bool,
    ) -> tuple[list[dict[str, Any]], bool]:
        items: list[dict[str, Any]] = []
        for _ in range(max_pages):
            page = await self._request(url, params, body_text=body_text)
            value = page.get("value")
            if not isinstance(value, list):
                raise GraphError("graph_error")
            items.extend(v for v in value if isinstance(v, dict))
            next_link = page.get("@odata.nextLink")
            if len(items) > limit:
                return items[:limit], True
            if len(items) == limit:
                return items, next_link is not None
            if next_link is None:
                return items, False
            if not is_allowed_next_link(next_link):
                _log.warning("ignoring disallowed @odata.nextLink")
                return items, True
            url = next_link
            params = None  # nextLink already carries the query
        return items, True  # max_pages exhausted with a nextLink pending


def _params(query: Query | None) -> dict[str, str] | None:
    if query is None:
        return None
    if not isinstance(query, Query):
        raise GraphError("invalid_input")
    return query.to_params() or None
