"""Async Gmail v1 + Google Calendar v3 HTTP client (CC-google-client).

Only ``https://gmail.googleapis.com/gmail/v1/users/me/`` and
``https://www.googleapis.com/calendar/v3/calendars/{id}/events`` for the configured
calendar ids (``HOOT_GOOGLE_CALENDARS``, default ``primary``) are ever contacted.
Every request passes :func:`check_google_request` in the transport; the only non-GET
request it lets through is the Gmail ``modify`` POST that adds/removes ``UNREAD`` or
(``move_messages``, ADR-20261107-mail-move Amendments #60) adds one user label this
client resolved from the configured move names and removes ``INBOX``.
Errors map to fixed :class:`GraphError` codes; bodies, URLs and tokens are never
logged or raised.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final, Literal
from urllib.parse import quote, unquote

import httpx2

from hoot.config import DEFAULT_CALENDAR_ID, MAIL_FOLDER_NAME_RE, MAX_CALENDARS
from hoot.google import validation as v
from hoot.graph.client import WriteGuardError
from hoot.graph.errors import ErrorCode, GraphError
from hoot.graph.limits import CappedTransport, ResponseTooLarge
from hoot.graph.validation import validate_range

GMAIL_HOST: Final = "gmail.googleapis.com"
CALENDAR_HOST: Final = "www.googleapis.com"
GMAIL_BASE_URL: Final = f"https://{GMAIL_HOST}/gmail/v1/users/me"
CALENDARS_URL: Final = f"https://{CALENDAR_HOST}/calendar/v3/calendars"
EVENTS_URL: Final = f"{CALENDARS_URL}/primary/events"
DEFAULT_CALENDARS: Final = frozenset({DEFAULT_CALENDAR_ID})


def events_url(calendar_id: str) -> str:
    """Events collection URL of a (validated) calendar id, percent-encoded exactly once."""
    return f"{CALENDARS_URL}/{quote(v.calendar_id(calendar_id), safe='')}/events"


DEFAULT_TIMEOUT_S: Final = 10.0
DEFAULT_DEADLINE_S: Final = 60.0
MAX_RETRIES: Final = 3
MAX_RETRY_AFTER_S: Final = 30.0
MAX_MAIL_RESULTS: Final = 50
MAX_EVENT_RESULTS: Final = 100
MAX_EVENT_PAGES: Final = 10
MAX_LABEL_IDS: Final = 10
MAX_CONCURRENCY: Final = 4
METADATA_HEADERS: Final = ("From", "Subject", "To", "Cc", "Date")
_RATE_LIMIT_REASONS: Final = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})
_TIMEZONE_RE: Final = re.compile(r"[A-Za-z0-9_+\-/]{1,64}")

# The only two bodies the write guard accepts (compact JSON, byte-exact).
MARK_READ_BODY: Final = b'{"removeLabelIds":["UNREAD"]}'
MARK_UNREAD_BODY: Final = b'{"addLabelIds":["UNREAD"]}'
# Label move (#60): ``{"addLabelIds":["<id>"],"removeLabelIds":["INBOX"]}`` byte-exact,
# ``<id>`` a user label id this client resolved from configured names (see the guard).
MOVE_BODY_RE: Final = re.compile(
    rb'\{"addLabelIds":\["([A-Za-z0-9_]{1,64})"\],"removeLabelIds":\["INBOX"\]\}'
)
# Gmail system label ids: never a move target, even if a user label claimed one.
SYSTEM_LABEL_IDS: Final = frozenset(
    {"INBOX", "SPAM", "TRASH", "UNREAD", "STARRED", "IMPORTANT", "SENT", "DRAFT", "CHAT"}
)


# User label ids as Gmail issues them; the guard accepts nothing else as a move target.
USER_LABEL_ID_RE: Final = re.compile(r"Label_[0-9]+")


def is_system_label_id(label_id: str) -> bool:
    return label_id in SYSTEM_LABEL_IDS or label_id.startswith("CATEGORY_")


def _ascii_lower(s: str) -> str:
    """Lowercase ASCII A-Z only (unlike ``casefold``, never maps non-ASCII to ASCII)."""
    return s.translate(_ASCII_LOWER)


_ASCII_LOWER: Final = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def move_body(label_id: str) -> bytes:
    """The exact move body for ``label_id`` (compact JSON, the form the guard accepts)."""
    return b'{"addLabelIds":["' + label_id.encode("ascii") + b'"],"removeLabelIds":["INBOX"]}'


MODIFY_URL_RE: Final = re.compile(
    r"https://gmail\.googleapis\.com/gmail/v1/users/me/messages/[0-9a-f]{8,32}/modify"
)

TokenProvider = Callable[[], Awaitable[str]]
Sleep = Callable[[float], Awaitable[None]]

_log = logging.getLogger(__name__)

# Allowed GET routes: (host, path regex, allowed query keys).
_Q_VALUE_RE: Final = re.compile(r"[A-Za-z0-9_\-:.+/]{1,512}")
_GET_ROUTES: Final[tuple[tuple[str, re.Pattern[str], frozenset[str]], ...]] = (
    (GMAIL_HOST, re.compile(r"/gmail/v1/users/me/profile"), frozenset()),
    (GMAIL_HOST, re.compile(r"/gmail/v1/users/me/labels"), frozenset()),
    (GMAIL_HOST, re.compile(r"/gmail/v1/users/me/labels/[A-Za-z0-9_]{1,64}"), frozenset()),
    (
        GMAIL_HOST,
        re.compile(r"/gmail/v1/users/me/messages"),
        frozenset({"labelIds", "q", "maxResults", "pageToken", "includeSpamTrash"}),
    ),
    (
        GMAIL_HOST,
        re.compile(r"/gmail/v1/users/me/messages/[0-9a-f]{8,32}"),
        frozenset({"format", "metadataHeaders"}),
    ),
)
_EVENTS_LIST_KEYS: Final = frozenset(  # calendar routes: see _calendar_keys
    {"singleEvents", "orderBy", "timeMin", "timeMax", "timeZone", "maxResults", "pageToken", "q"}
)
_EVENT_GET_KEYS: Final = frozenset({"timeZone"})
_CALENDARS_PREFIX: Final = b"/calendar/v3/calendars/"
# A once-encoded calendar id: unreserved characters or uppercase %XX escapes.
_CAL_SEGMENT_RE: Final = re.compile(rb"(?:[A-Za-z0-9._\-]|%[0-9A-F]{2}){1,1024}")
_EVENT_SEGMENT_RE: Final = re.compile(rb"[A-Za-z0-9_]{1,1024}")


def _calendar_keys(raw_path: bytes, calendars: frozenset[str]) -> frozenset[str]:
    """Allowed query keys for a ``/calendar/v3/calendars/{id}/events[/{eventId}]`` path.

    The single ``{id}`` segment is decoded once and must be a configured calendar id
    whose canonical encoding (``quote(id, safe='')``) is byte-identical to the segment,
    so double-encoding, lowercase escapes, needless escapes and ``%2F`` never match.
    """
    parts = raw_path[len(_CALENDARS_PREFIX) :].split(b"/")
    if len(parts) not in (2, 3) or parts[1] != b"events":
        raise WriteGuardError
    segment = parts[0]
    if _CAL_SEGMENT_RE.fullmatch(segment) is None:
        raise WriteGuardError
    text = segment.decode("ascii")
    try:
        decoded = unquote(text, errors="strict")
    except UnicodeDecodeError:
        raise WriteGuardError from None
    if decoded not in calendars or quote(decoded, safe="") != text:
        raise WriteGuardError
    if len(parts) == 2:
        return _EVENTS_LIST_KEYS
    if _EVENT_SEGMENT_RE.fullmatch(parts[2]) is None:
        raise WriteGuardError
    return _EVENT_GET_KEYS


def _check_params(url: httpx2.URL, keys: frozenset[str]) -> None:
    for key, value in url.params.multi_items():
        if key not in keys:
            raise WriteGuardError
        if key != "q" and _Q_VALUE_RE.fullmatch(value) is None:
            raise WriteGuardError


def _check_get(url: httpx2.URL, calendars: frozenset[str]) -> None:
    if url.scheme != "https" or url.port is not None or url.userinfo or url.fragment:
        raise WriteGuardError
    raw_path = url.raw_path.split(b"?", 1)[0]
    if url.host == CALENDAR_HOST and raw_path.startswith(_CALENDARS_PREFIX):
        _check_params(url, _calendar_keys(raw_path, calendars))
        return
    if b"%" in raw_path:
        raise WriteGuardError
    for host, path_re, keys in _GET_ROUTES:
        if url.host == host and path_re.fullmatch(url.path) is not None:
            _check_params(url, keys)
            return
    raise WriteGuardError


def check_google_request(
    method: str,
    url: str,
    body: bytes,
    calendars: frozenset[str] = DEFAULT_CALENDARS,
    move_labels: frozenset[str] = frozenset(),
) -> None:
    """Production write guard: raise :class:`WriteGuardError` unless the request is allowed.

    GET: only the fixed Gmail routes and ``calendars/{id}/events[/{eventId}]`` for an
    ``id`` in ``calendars`` (the configured allowlist), with known query keys and no
    body. The only other request: ``POST`` to ``MODIFY_URL_RE`` (no query/fragment)
    with body byte-exactly ``MARK_READ_BODY``, ``MARK_UNREAD_BODY`` or
    :func:`move_body` of a label id matching ``USER_LABEL_ID_RE`` (``Label_<digits>``)
    that is in ``move_labels`` (the ids the client currently holds for the configured
    move names in this process; never tool input).
    """
    if method == "GET":
        if body:
            raise WriteGuardError
        try:
            parsed = httpx2.URL(url)
        except (httpx2.InvalidURL, TypeError, ValueError):
            raise WriteGuardError from None
        _check_get(parsed, calendars)
        return
    if method != "POST" or MODIFY_URL_RE.fullmatch(url) is None:
        raise WriteGuardError
    if body in (MARK_READ_BODY, MARK_UNREAD_BODY):
        return
    match = MOVE_BODY_RE.fullmatch(body)
    if match is None:
        raise WriteGuardError
    label = match.group(1).decode("ascii")
    if (
        label not in move_labels
        or is_system_label_id(label)
        or USER_LABEL_ID_RE.fullmatch(label) is None
    ):
        raise WriteGuardError


class _GoogleWriteGuard(httpx2.AsyncBaseTransport):
    """Wraps the real transport; every request passes :func:`check_google_request` first."""

    def __init__(
        self,
        inner: httpx2.AsyncBaseTransport,
        calendars: frozenset[str],
        move_labels: dict[str, str] | None = None,
    ) -> None:
        self._inner = inner
        self._calendars = calendars
        # Shared with (and only written by) GoogleClient.resolve_move_label: configured
        # name key -> latest resolved id. Only the current ids are allowed.
        self._move_labels = move_labels if move_labels is not None else {}

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        try:
            check_google_request(
                request.method,
                str(request.url),
                body,
                self._calendars,
                frozenset(self._move_labels.values()),
            )
        except WriteGuardError:
            _log.warning("google write guard blocked a %s request", request.method[:10])
            raise
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def _retry_after(response: httpx2.Response) -> float | None:
    """Seconds from ``Retry-After`` (clamped), or None when absent/unparseable."""
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    raw = raw.strip()
    try:
        delay = float(raw)
    except ValueError:
        try:
            delay = (parsedate_to_datetime(raw) - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError):
            return None
    if not math.isfinite(delay):
        return None
    return min(max(delay, 0.0), MAX_RETRY_AFTER_S)


def _is_rate_limit_403(response: httpx2.Response) -> bool:
    """True for a 403 whose (never logged) error reason is a rate limit."""
    try:
        data = response.json()
        errors = data["error"]["errors"]
        return any(isinstance(e, dict) and e.get("reason") in _RATE_LIMIT_REASONS for e in errors)
    except (ValueError, KeyError, TypeError):
        return False


def _status_code_error(status: int, rate_limited: bool) -> ErrorCode:
    if status == 400:
        return "invalid_input"
    if status == 401:
        return "auth_required"
    if status == 403:
        return "throttled" if rate_limited else "forbidden"
    if status == 404:
        return "not_found"
    if status in (429, 503):
        return "throttled"
    return "graph_error"


def _bounded_int(value: object, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise GraphError("invalid_input")
    return value


def _time_zone(value: object) -> str:
    if not isinstance(value, str) or _TIMEZONE_RE.fullmatch(value) is None:
        raise GraphError("invalid_input")
    return value


Params = list[tuple[str, str | int | float | bool | None]]


class GoogleClient:
    """Minimal async Gmail/Calendar client: typed GETs, two typed modify POSTs, bounded retries."""

    def __init__(
        self,
        token_provider: TokenProvider,
        transport: httpx2.AsyncBaseTransport | None = None,
        *,
        sleep: Sleep = asyncio.sleep,
        timeout: float = DEFAULT_TIMEOUT_S,
        deadline: float = DEFAULT_DEADLINE_S,
        calendar_ids: Sequence[str] = (DEFAULT_CALENDAR_ID,),
        move_label_names: Sequence[str] = (),
    ) -> None:
        if not deadline > 0:
            raise GraphError("invalid_input")
        if isinstance(calendar_ids, str) or not 1 <= len(calendar_ids) <= MAX_CALENDARS:
            raise GraphError("invalid_input")
        ids = tuple(v.calendar_id(cid) for cid in calendar_ids)
        if len(set(ids)) != len(ids):
            raise GraphError("invalid_input")
        self._calendars = frozenset(ids)
        if isinstance(move_label_names, str) or not all(
            isinstance(n, str) and MAIL_FOLDER_NAME_RE.fullmatch(n) for n in move_label_names
        ):
            raise GraphError("invalid_input")
        # Configured move names (HOOT_MAIL_MOVE_FOLDERS) and, per name (ASCII-lowercase
        # key), the label id of its latest resolution. A re-resolve replaces the old id,
        # so a renamed/re-pointed label stops being allowed. The guard reads the values.
        self._move_names = tuple(move_label_names)
        self._move_labels: dict[str, str] = {}
        self._deadline = deadline
        self._token_provider = token_provider
        self._sleep = sleep
        self._http = httpx2.AsyncClient(
            transport=_GoogleWriteGuard(
                CappedTransport(transport or httpx2.AsyncHTTPTransport(trust_env=False)),
                self._calendars,
                self._move_labels,
            ),
            timeout=httpx2.Timeout(timeout),
            follow_redirects=False,
            trust_env=False,
            headers={"Accept": "application/json"},
        )

    def __repr__(self) -> str:
        return "GoogleClient()"

    async def __aenter__(self) -> GoogleClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- transport -----------------------------------------------------------------

    async def _token(self) -> str:
        try:
            token = await self._token_provider()
        except Exception:
            _log.warning("token provider failed")
            raise GraphError("auth_required") from None
        if not isinstance(token, str) or not token:
            raise GraphError("auth_required")
        return token

    async def _with_retries(
        self, send: Callable[[str], Awaitable[httpx2.Response]]
    ) -> httpx2.Response:
        """Send; retry ≤3 times on 429/503/403-rate-limit only when ``Retry-After`` is given."""
        attempt = 0
        while True:
            token = await self._token()  # per attempt: a refreshed token after waits
            try:
                response = await send(token)
            except WriteGuardError:
                raise
            except ResponseTooLarge:
                _log.warning("google response exceeded the size cap; discarded")
                raise GraphError("graph_error") from None
            except httpx2.TimeoutException:
                _log.warning("google request timed out")
                raise GraphError("timeout") from None
            except httpx2.HTTPError:
                _log.warning("google request failed (transport error)")
                raise GraphError("graph_error") from None

            status = response.status_code
            if 200 <= status < 300:
                return response
            rate_limited = status == 403 and _is_rate_limit_403(response)
            delay = _retry_after(response)
            if (
                (status in (429, 503) or rate_limited)
                and delay is not None
                and attempt < MAX_RETRIES
            ):
                attempt += 1
                _log.info("google throttled (status %d), retry %d in %.1fs", status, attempt, delay)
                await response.aclose()
                await self._sleep(delay)
                continue
            code = _status_code_error(status, rate_limited)
            _log.warning("google error status=%d code=%s", status, code)
            await response.aclose()
            raise GraphError(code)

    async def _get_json(self, url: str, params: Params | None = None) -> dict[str, Any]:
        async def send(token: str) -> httpx2.Response:
            return await self._http.get(
                url,
                params=httpx2.QueryParams(params or []),
                headers={"Authorization": f"Bearer {token}"},
            )

        response = await self._with_retries(send)
        try:
            data = response.json()
        except ValueError:
            raise GraphError("graph_error") from None
        if not isinstance(data, dict):
            raise GraphError("graph_error")
        return data

    async def _deadlined[T](self, coro: Awaitable[T]) -> T:
        try:
            async with asyncio.timeout(self._deadline):
                return await coro
        except TimeoutError:
            _log.warning("google call exceeded deadline")
            raise GraphError("timeout") from None

    # -- Gmail ---------------------------------------------------------------------

    async def list_labels(self) -> list[dict[str, Any]]:
        data = await self._deadlined(self._get_json(f"{GMAIL_BASE_URL}/labels"))
        labels = data.get("labels", [])
        if not isinstance(labels, list):
            raise GraphError("graph_error")
        return [item for item in labels if isinstance(item, dict)]

    async def get_label(self, label_id: str) -> dict[str, Any]:
        lid = v.label_id(label_id)
        return await self._deadlined(self._get_json(f"{GMAIL_BASE_URL}/labels/{lid}"))

    async def get_labels(
        self, label_ids: Sequence[str], concurrency: int = MAX_CONCURRENCY
    ) -> list[dict[str, Any] | GraphError]:
        """Label details (input order) under ONE overall deadline; per-label failures
        are returned, not raised (a label deleted meanwhile is ``not_found``)."""
        if isinstance(label_ids, str):
            raise GraphError("invalid_input")
        sem = asyncio.Semaphore(_bounded_int(concurrency, 1, MAX_CONCURRENCY))

        async def one(label_id: str) -> dict[str, Any] | GraphError:
            try:
                lid = v.label_id(label_id)
            except GraphError as exc:
                return exc
            async with sem:
                try:
                    return await self._get_json(f"{GMAIL_BASE_URL}/labels/{lid}")
                except GraphError as exc:
                    return exc

        async def run() -> list[dict[str, Any] | GraphError]:
            return list(await asyncio.gather(*(one(lid) for lid in label_ids)))

        return await self._deadlined(run())

    async def get_profile(self) -> dict[str, Any]:
        return await self._deadlined(self._get_json(f"{GMAIL_BASE_URL}/profile"))

    async def list_message_ids(
        self,
        *,
        label_ids: tuple[str, ...],
        q: str | None,
        max_results: int,
        page_token: str | None,
        include_spam_trash: bool,
    ) -> tuple[list[str], str | None]:
        """One page of message ids (≤50) and the next ``pageToken`` (validated) or None."""
        if not isinstance(label_ids, tuple) or len(label_ids) > MAX_LABEL_IDS:
            raise GraphError("invalid_input")
        if not isinstance(include_spam_trash, bool):
            raise GraphError("invalid_input")
        params: Params = [("labelIds", v.label_id(lid)) for lid in label_ids]
        if q is not None:
            params.append(("q", v.gmail_query(q)))
        params.append(("maxResults", str(_bounded_int(max_results, 1, MAX_MAIL_RESULTS))))
        if page_token is not None:
            params.append(("pageToken", v.page_token(page_token)))
        params.append(("includeSpamTrash", "true" if include_spam_trash else "false"))

        data = await self._deadlined(self._get_json(f"{GMAIL_BASE_URL}/messages", params))
        messages = data.get("messages", [])
        if not isinstance(messages, list):
            raise GraphError("graph_error")
        ids: list[str] = []
        for item in messages[:MAX_MAIL_RESULTS]:
            if not isinstance(item, dict):
                raise GraphError("graph_error")
            try:
                ids.append(v.message_id(item.get("id")))
            except GraphError:
                raise GraphError("graph_error") from None
        next_token = data.get("nextPageToken")
        if next_token is None:
            return ids, None
        try:
            return ids, v.page_token(next_token)
        except GraphError:
            raise GraphError("graph_error") from None

    async def get_message(
        self, message_id: str, *, fmt: Literal["metadata", "full"]
    ) -> dict[str, Any]:
        return await self._deadlined(self._get_message(message_id, fmt))

    async def _get_message(self, message_id: str, fmt: str) -> dict[str, Any]:
        mid = v.message_id(message_id)
        if fmt == "metadata":
            params: Params = [("format", "metadata")]
            params.extend(("metadataHeaders", h) for h in METADATA_HEADERS)
        elif fmt == "full":
            params = [("format", "full")]
        else:
            raise GraphError("invalid_input")
        return await self._get_json(f"{GMAIL_BASE_URL}/messages/{mid}", params)

    async def get_messages_metadata(
        self, ids: Sequence[str], concurrency: int = MAX_CONCURRENCY
    ) -> list[dict[str, Any] | GraphError]:
        """Metadata for each id (input order); per-id failures are returned, not raised."""
        if isinstance(ids, str) or len(ids) > MAX_MAIL_RESULTS:
            raise GraphError("invalid_input")
        sem = asyncio.Semaphore(_bounded_int(concurrency, 1, MAX_CONCURRENCY))

        async def one(mid: str) -> dict[str, Any] | GraphError:
            try:
                v.message_id(mid)
            except GraphError as exc:
                return exc
            async with sem:
                try:
                    return await self._get_message(mid, "metadata")
                except GraphError as exc:
                    return exc

        async def run() -> list[dict[str, Any] | GraphError]:
            return list(await asyncio.gather(*(one(mid) for mid in ids)))

        return await self._deadlined(run())

    async def set_message_unread(self, message_id: str, unread: bool) -> None:
        """POST ``messages/{id}/modify`` adding/removing ``UNREAD`` (``mark_read``).

        The body is one of two constants; the response is discarded unread. Retried
        only when Google sends ``Retry-After``. The transport guard re-checks it.
        """
        if not isinstance(unread, bool):
            raise GraphError("invalid_input")
        url = f"{GMAIL_BASE_URL}/messages/{v.message_id(message_id)}/modify"
        if MODIFY_URL_RE.fullmatch(url) is None:  # pragma: no cover - message_id guarantees
            raise GraphError("invalid_input")
        body = MARK_UNREAD_BODY if unread else MARK_READ_BODY

        async def send(token: str) -> httpx2.Response:
            return await self._http.post(
                url,
                content=body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            )

        async def run() -> None:
            response = await self._with_retries(send)
            await response.aclose()

        await self._deadlined(run())

    async def resolve_move_label(self, name: str) -> str:
        """Id of the user label named ``name`` (one of the configured move names).

        ``invalid_input`` (no request) unless ``name`` is a configured name (ignoring
        ASCII case). Lists labels (bounded by the client deadline); labels whose name does
        not fullmatch ``MAIL_FOLDER_NAME_RE`` are ignored (so non-ASCII homoglyphs such as
        the Kelvin sign or long s can neither match nor make the real label ambiguous).
        Exactly one remaining ``type == "user"`` label whose name equals ``name`` ignoring
        ASCII case must exist, else ``not_found``. Labels are never created; system labels
        never match. The id replaces any earlier one for this name in the guard allowlist.
        """
        if not isinstance(name, str) or MAIL_FOLDER_NAME_RE.fullmatch(name) is None:
            raise GraphError("invalid_input")
        key = _ascii_lower(name)
        if key not in {_ascii_lower(n) for n in self._move_names}:
            raise GraphError("invalid_input")
        labels = await self.list_labels()
        matches = [
            item
            for item in labels
            if item.get("type") == "user"
            and isinstance(item.get("name"), str)
            and MAIL_FOLDER_NAME_RE.fullmatch(item["name"]) is not None
            and _ascii_lower(item["name"]) == key
        ]
        if len(matches) != 1:
            raise GraphError("not_found")
        try:
            label_id = v.label_id(matches[0].get("id"))
        except GraphError:
            raise GraphError("graph_error") from None
        if is_system_label_id(label_id) or USER_LABEL_ID_RE.fullmatch(label_id) is None:
            raise GraphError("not_found")
        self._move_labels[key] = label_id
        return label_id

    async def move_message(self, message_id: str, label_id: str) -> None:
        """POST ``messages/{id}/modify`` adding ``label_id`` and removing ``INBOX``.

        ``label_id`` must be a current result of :meth:`resolve_move_label` in this
        process (``invalid_input`` otherwise, no request); the transport guard re-checks it. The
        message id does not change; the response is discarded unread.
        """
        if not isinstance(label_id, str) or label_id not in self._move_labels.values():
            raise GraphError("invalid_input")
        url = f"{GMAIL_BASE_URL}/messages/{v.message_id(message_id)}/modify"
        if MODIFY_URL_RE.fullmatch(url) is None:  # pragma: no cover - message_id guarantees
            raise GraphError("invalid_input")
        body = move_body(label_id)

        async def send(token: str) -> httpx2.Response:
            return await self._http.post(
                url,
                content=body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            )

        async def run() -> None:
            response = await self._with_retries(send)
            await response.aclose()

        await self._deadlined(run())

    # -- Calendar ------------------------------------------------------------------

    def _events_url(self, calendar_id: object) -> str:
        """URL of a configured calendar's events; ``invalid_input`` otherwise (no request)."""
        cid = v.calendar_id(calendar_id)
        if cid not in self._calendars:
            raise GraphError("invalid_input")
        return events_url(cid)

    def _events_params(
        self,
        time_min: datetime,
        time_max: datetime,
        time_zone: str,
        q: str | None,
        max_results: int,
        max_pages: int,
    ) -> tuple[Params, int]:
        validate_range(time_min, time_max)
        base: Params = [
            ("singleEvents", "true"),
            ("orderBy", "startTime"),
            ("timeMin", v.rfc3339(time_min)),
            ("timeMax", v.rfc3339(time_max)),
            ("timeZone", _time_zone(time_zone)),
            ("maxResults", str(_bounded_int(max_results, 1, MAX_EVENT_RESULTS))),
        ]
        if q is not None:
            base.append(("q", v.gmail_query(q)))
        return base, _bounded_int(max_pages, 1, MAX_EVENT_PAGES)

    async def _list_events_run(
        self, url: str, base: Params, pages: int
    ) -> tuple[list[dict[str, Any]], bool]:
        items: list[dict[str, Any]] = []
        token: str | None = None
        for _ in range(pages):
            params = list(base)
            if token is not None:
                params.append(("pageToken", token))
            data = await self._get_json(url, params)
            value = data.get("items", [])
            if not isinstance(value, list):
                raise GraphError("graph_error")
            items.extend(item for item in value if isinstance(item, dict))
            nxt = data.get("nextPageToken")
            if nxt is None:
                return items, False
            try:
                token = v.page_token(nxt)
            except GraphError:
                raise GraphError("graph_error") from None
        return items, True

    async def list_events(
        self,
        *,
        time_min: datetime,
        time_max: datetime,
        time_zone: str,
        q: str | None,
        max_results: int,
        max_pages: int,
        calendar_id: str = DEFAULT_CALENDAR_ID,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Expanded events of one configured calendar in ``[time_min, time_max)``
        (≤366 days); ``truncated`` if a ``nextPageToken`` is still pending after
        ``max_pages`` pages."""
        url = self._events_url(calendar_id)
        base, pages = self._events_params(time_min, time_max, time_zone, q, max_results, max_pages)
        return await self._deadlined(self._list_events_run(url, base, pages))

    async def list_events_many(
        self,
        calendar_ids: Sequence[str],
        *,
        time_min: datetime,
        time_max: datetime,
        time_zone: str,
        q: str | None,
        max_results: int,
        max_pages: int,
        concurrency: int = MAX_CONCURRENCY,
    ) -> list[tuple[list[dict[str, Any]], bool] | GraphError]:
        """:meth:`list_events` for several configured calendars concurrently under ONE
        overall deadline (input order). Per-calendar failures are returned, not raised;
        invalid parameters or an unconfigured id raise ``invalid_input`` before any request."""
        if isinstance(calendar_ids, str) or not 1 <= len(calendar_ids) <= MAX_CALENDARS:
            raise GraphError("invalid_input")
        urls = [self._events_url(cid) for cid in calendar_ids]
        base, pages = self._events_params(time_min, time_max, time_zone, q, max_results, max_pages)
        sem = asyncio.Semaphore(_bounded_int(concurrency, 1, MAX_CONCURRENCY))

        async def one(url: str) -> tuple[list[dict[str, Any]], bool] | GraphError:
            async with sem:
                try:
                    return await self._list_events_run(url, base, pages)
                except GraphError as exc:
                    return exc

        async def run() -> list[tuple[list[dict[str, Any]], bool] | GraphError]:
            # GraphErrors are values; anything else (a bug, a non-Graph failure) cancels
            # the sibling requests and is re-raised as-is (not wrapped in a group).
            tasks = [asyncio.ensure_future(one(url)) for url in urls]
            try:
                return list(await asyncio.gather(*tasks))
            except BaseException:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise

        return await self._deadlined(run())

    async def get_event(
        self, event_id: str, *, time_zone: str, calendar_id: str = DEFAULT_CALENDAR_ID
    ) -> dict[str, Any]:
        url = self._events_url(calendar_id)
        eid = v.event_id(event_id)
        params: Params = [("timeZone", _time_zone(time_zone))]
        return await self._deadlined(self._get_json(f"{url}/{eid}", params))


__all__ = [
    "CALENDARS_URL",
    "CALENDAR_HOST",
    "EVENTS_URL",
    "GMAIL_BASE_URL",
    "GMAIL_HOST",
    "GoogleClient",
    "WriteGuardError",
    "check_google_request",
    "events_url",
]
