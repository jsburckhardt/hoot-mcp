"""Async Microsoft Graph HTTP client (CC-graph-client).

Only ``https://graph.microsoft.com/v1.0`` is ever contacted. Errors are mapped to
fixed codes; response bodies, URLs and tokens are never logged or raised.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import httpx2

from hoot.graph.errors import ErrorCode, GraphError
from hoot.graph.limits import CappedTransport, ResponseTooLarge
from hoot.graph.query import Query
from hoot.graph.validation import MAX_ID_LENGTH, validate_write_id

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
# The only non-GET requests hoot may send, enforced by _WriteGuard: the mark PATCH
# (ADR-20261029-mail-mark) and the move POST (ADR-20261107-mail-move).
WRITE_URL_RE: Final = re.compile(
    r"https://graph\.microsoft\.com/v1\.0/me/messages/[A-Za-z0-9_\-=+]+"
)
MOVE_URL_RE: Final = re.compile(
    r"https://graph\.microsoft\.com/v1\.0/me/messages/[A-Za-z0-9_\-=+]+/move"
)
# Same charset and length bound as validate_write_id (MAX_ID_LENGTH, single source).
_WRITE_ID_BODY_RE: Final = re.compile(rf"[A-Za-z0-9_\-=+]{{1,{MAX_ID_LENGTH}}}")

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


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """``json.loads`` hook: a repeated key makes the body invalid (ValueError)."""
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate key")
    return data


def check_request(method: str, url: str, body: bytes) -> None:
    """Production write guard: raise unless the request is an allowed GET, the mark PATCH
    or the move POST.

    GET: only ``https://graph.microsoft.com/v1.0/...`` with no body. ``PATCH``: only to
    ``WRITE_URL_RE`` (no query/fragment) with body exactly ``{"isRead": <bool>}``.
    ``POST``: only to ``MOVE_URL_RE`` (no query/fragment) with body exactly
    ``{"destinationId": <write id>}``. Nothing else. Runs in the transport, so it holds
    for every request the client sends, whatever code path built it.
    """
    if method == "GET":
        if url.startswith(GRAPH_BASE_URL + "/") and not body:
            return
        raise WriteGuardError
    if method == "PATCH" and WRITE_URL_RE.fullmatch(url) is not None:
        key = "isRead"
    elif method == "POST" and MOVE_URL_RE.fullmatch(url) is not None:
        key = "destinationId"
    else:
        raise WriteGuardError
    try:
        data = json.loads(body, object_pairs_hook=_unique_keys)
    except (ValueError, UnicodeDecodeError):
        raise WriteGuardError from None
    if not (isinstance(data, dict) and list(data) == [key]):
        raise WriteGuardError
    value = data[key]
    if key == "isRead" and isinstance(value, bool):
        return
    if (
        key == "destinationId"
        and isinstance(value, str)
        and _WRITE_ID_BODY_RE.fullmatch(value) is not None
    ):
        return
    raise WriteGuardError


class WriteGuardError(GraphError):
    """A request outside the allowed set was blocked before sending."""

    def __init__(self) -> None:
        super().__init__("invalid_input")


class _WriteGuard(httpx2.AsyncBaseTransport):
    """Wraps the real transport; every request passes :func:`check_request` first."""

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        try:
            check_request(request.method, str(request.url), body)
        except WriteGuardError:
            _log.warning("write guard blocked a %s request", request.method[:10])
            raise
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class GraphClient:
    """Minimal async Graph client: GET with paging, one typed PATCH, one typed POST
    (move), bounded retries."""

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
            transport=_WriteGuard(
                CappedTransport(transport or httpx2.AsyncHTTPTransport(trust_env=False))
            ),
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

    async def _send_get(self, url: str, params: dict[str, str] | None, body_text: bool) -> Any:
        headers = {
            "Authorization": f"Bearer {await self._token()}",
            "Prefer": self._prefer(body_text),
        }
        return await self._http.get(url, params=params, headers=headers)

    async def _send_mark(self, url: str, is_read: bool) -> Any:
        """The dedicated mark-read PATCH; body built here from a bool and nothing else."""
        headers = {"Authorization": f"Bearer {await self._token()}"}
        return await self._http.patch(url, json={"isRead": is_read}, headers=headers)

    async def _send_move(self, url: str, folder_id: str) -> Any:
        """The dedicated move POST; body built here from a validated folder id only."""
        headers = {"Authorization": f"Bearer {await self._token()}"}
        return await self._http.post(url, json={"destinationId": folder_id}, headers=headers)

    async def _with_retries(
        self,
        send: Callable[[], Awaitable[httpx2.Response]],
        *,
        write: bool,
        retry_statuses: frozenset[int] = frozenset({429, 503}),
    ) -> httpx2.Response:
        """Send with bounded retries on ``retry_statuses`` (429/503 by default).

        Returns a 2xx response or raises GraphError.
        """
        attempt = 0
        while True:
            # Token fetched per attempt so a refreshed token is used after throttling waits.
            try:
                response = await send()
            except ResponseTooLarge:
                _log.warning("graph response exceeded the size cap; discarded")
                raise GraphError("graph_error") from None
            except httpx2.TimeoutException:
                _log.warning("graph request timed out")
                raise GraphError("timeout") from None
            except httpx2.HTTPError:
                _log.warning("graph request failed (transport error)")
                raise GraphError("graph_error") from None

            status = response.status_code
            # PATCH {"isRead": b} is idempotent, but retry it only when Graph says when.
            retryable = not write or "retry-after" in response.headers
            if status in retry_statuses and retryable and attempt < MAX_RETRIES:
                delay = _retry_after(response)
                attempt += 1
                _log.info("graph throttled (status %d), retry %d in %.1fs", status, attempt, delay)
                await response.aclose()
                await self._sleep(delay)
                continue

            if not 200 <= status < 300:
                request_id = _request_id(response)
                code = _status_code_error(status)
                _log.warning(
                    "graph error status=%d code=%s request_id=%s", status, code, request_id
                )
                await response.aclose()
                raise GraphError(code, request_id)
            return response

    async def _request(
        self, url: str, params: dict[str, str] | None, *, body_text: bool
    ) -> dict[str, Any]:
        """GET with retries, returning the JSON object body."""
        response = await self._with_retries(
            lambda: self._send_get(url, params, body_text), write=False
        )
        request_id = _request_id(response)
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
        is checked by :func:`validate_write_id` (no ``/``, no percent-encoding needed);
        the response body is discarded unread. The transport guard re-checks the request.
        """
        if not isinstance(is_read, bool):
            raise GraphError("invalid_input")
        segment = validate_write_id(message_id)
        if "%" in segment:  # pragma: no cover - validate_write_id guarantees this
            raise GraphError("invalid_input")
        url = f"{GRAPH_BASE_URL}/me/messages/{segment}"
        if WRITE_URL_RE.fullmatch(url) is None:  # pragma: no cover - ditto
            raise GraphError("invalid_input")
        try:
            async with asyncio.timeout(self._deadline):
                response = await self._with_retries(
                    lambda: self._send_mark(url, is_read), write=True
                )
                await response.aclose()  # the updated message is never read or returned
        except TimeoutError:
            _log.warning("graph call exceeded deadline")
            raise GraphError("timeout") from None

    async def move_message(self, message_id: str, folder_id: str) -> str:
        """POST ``/me/messages/{id}/move`` with body exactly ``{"destinationId": folder_id}``.

        ADR-20261107-mail-move. Both ids pass :func:`validate_write_id`. Returns the moved
        message's NEW id (Graph assigns one), validated the same way; every other field of
        the response is discarded. A missing/invalid new id raises ``graph_error`` (the
        move may have happened). Not idempotent: retried only on 429 with ``Retry-After``
        (throttled requests are rejected before processing), never on 503 or transport
        errors/timeouts (outcome unknown).
        """
        segment = validate_write_id(message_id)
        destination = validate_write_id(folder_id)
        url = f"{GRAPH_BASE_URL}/me/messages/{segment}/move"
        if MOVE_URL_RE.fullmatch(url) is None:  # pragma: no cover - validate_write_id
            raise GraphError("invalid_input")
        try:
            async with asyncio.timeout(self._deadline):
                response = await self._with_retries(
                    lambda: self._send_move(url, destination),
                    write=True,
                    retry_statuses=frozenset({429}),
                )
                request_id = _request_id(response)
                try:
                    data = response.json()
                except ValueError:
                    data = None
                finally:
                    await response.aclose()
        except TimeoutError:
            _log.warning("graph call exceeded deadline")
            raise GraphError("timeout") from None
        new_id = data.get("id") if isinstance(data, dict) else None
        try:
            return validate_write_id(new_id)  # type: ignore[arg-type]
        except GraphError:
            raise GraphError("graph_error", request_id) from None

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
