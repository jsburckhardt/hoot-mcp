"""Google OAuth 2.0 for installed apps: loopback + PKCE, refresh, revoke (CC-google-auth).

ADR-20261102-google-oauth. Own minimal client on ``httpx2`` + stdlib (no new
dependency). Codes, verifiers, tokens and the client secret never reach logs,
stdout/stderr, exception messages or ``repr``; every failure is a fixed
:class:`~hoot.auth.errors.AuthError` raised ``from None``.

Keyring entries (``hoot.auth.store``, service ``hoot-mcp``) are named
``google:<client_id>[:<account>]`` with index ``google:<client_id>/index``; a
Microsoft client id (GUID) never starts with ``google:``, so the providers never
alias. Value: JSON ``{"v":1,"refresh_token","access_token","expires_at","scope","email"}``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import weakref
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx2

from hoot.auth import store
from hoot.auth.errors import AuthError
from hoot.config import (
    CALENDAR_EVENTS,
    CALENDAR_EVENTS_READONLY,
    CAP_MAIL_MARK,
    CAP_MAIL_MOVE,
    ENV_ALLOW_MAIL_MARK,
    ENV_ALLOW_MAIL_MOVE,
    ENV_MAIL_MOVE_FOLDERS,
    FLAGS_HINT,
    GMAIL_MODIFY,
    GMAIL_READONLY,
    GOOGLE_CAPABILITY_SCOPES,
    PROVIDER_GOOGLE,
    Config,
    ConfigError,
    capability_scopes,
    enabled_capabilities,
    required_scopes,
)
from hoot.google.loopback import Listener

AUTH_ENDPOINT: Final = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL: Final = "https://oauth2.googleapis.com/token"  # noqa: S105 - endpoint, not a secret
REVOKE_URL: Final = "https://oauth2.googleapis.com/revoke"
PROFILE_URL: Final = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
PERMISSIONS_URL: Final = "https://myaccount.google.com/permissions"
KEY_PREFIX: Final = "google:"
LOGIN_TIMEOUT: Final = 300.0
HTTP_TIMEOUT: Final = 20.0
REFRESH_MARGIN: Final = 60  # seconds: refresh tokens expiring sooner than this
ENTRY_VERSION: Final = 1
MAX_CODE_LEN: Final = 2048

_CODE_FORM: Final = frozenset(
    {"grant_type", "code", "code_verifier", "redirect_uri", "client_id", "client_secret"}
)
_REFRESH_FORM: Final = frozenset({"grant_type", "refresh_token", "client_id", "client_secret"})
_CODE_RE: Final = re.compile(rf"^[\x21-\x7e]{{1,{MAX_CODE_LEN}}}$")
_EMAIL_RE: Final = re.compile(r"^[^\s@\x00-\x1f\x7f]{1,64}@[^\s@\x00-\x1f\x7f]{1,255}$")

_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)

# Tests replace this with an ``httpx2.MockTransport``; production uses the real one.
_transport_factory: Callable[[], httpx2.AsyncBaseTransport] = lambda: httpx2.AsyncHTTPTransport(  # noqa: E731
    trust_env=False
)


# --- pure helpers ---------------------------------------------------------------


def store_key(client_id: str) -> str:
    """Keyring name prefix for a Google client id (never aliases a Microsoft GUID)."""
    return KEY_PREFIX + client_id


def request_scopes(config: Config) -> list[str]:
    """Google scopes to request: ``gmail.modify`` replaces ``gmail.readonly`` when
    ``mail.mark`` and/or ``mail.move`` is enabled (one shared grant).

    Invariant: mail is always enabled for Google (``mail.read`` is in every
    capability set), so a Gmail scope is always requested. Login depends on it:
    the account address (and the ``--expect`` check) comes from the Gmail profile.
    A calendar-only configuration is rejected here rather than failing later.
    """
    scopes = required_scopes(enabled_capabilities(config), PROVIDER_GOOGLE)
    if not scopes:
        raise ConfigError("no capability with a Google scope is enabled")
    if not scopes & {GMAIL_READONLY, GMAIL_MODIFY}:
        raise ConfigError(
            "Google sign-in needs a Gmail scope (the account address comes from the Gmail "
            "profile); mail cannot be disabled for --provider google"
        )
    return sorted(scopes)


def gmail_modify_granted(granted: frozenset[str]) -> bool:
    """True if ``granted`` includes ``gmail.modify`` (needed by mark_read AND move_messages)."""
    return GOOGLE_CAPABILITY_SCOPES[CAP_MAIL_MARK] in granted


def mail_mark_granted(granted: frozenset[str]) -> bool:
    """Compatibility alias of :func:`gmail_modify_granted` (also gates move_messages)."""
    return gmail_modify_granted(granted)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def pkce_pair() -> tuple[str, str]:
    """``(verifier, challenge)``: 86-char RFC 7636 verifier, S256 challenge."""
    verifier = secrets.token_urlsafe(64)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def new_state() -> str:
    return secrets.token_urlsafe(32)


def build_auth_url(
    client_id: str,
    redirect_uri: str,
    scopes: list[str],
    state: str,
    challenge: str,
    login_hint: str | None = None,
) -> str:
    """Authorization URL (contains no secret: no verifier, no client secret).

    ``login_hint`` (the ``--expect`` address) only pre-selects the account in
    Google's chooser; the exact (case-insensitive) match is still enforced
    against the Gmail profile address after the exchange.
    """
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"{AUTH_ENDPOINT}?{urlencode(params)}"


_SCOPE_NAME_RE: Final = re.compile(
    r"^(?:https://www\.googleapis\.com/auth/[a-z0-9._-]{1,64}|openid|email|profile)$"
)


_IDENTITY_SCOPES: Final = frozenset(
    {
        "openid",
        "email",
        "profile",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
    }
)
_KNOWN_GOOGLE_SCOPES: Final = frozenset(
    {GMAIL_READONLY, GMAIL_MODIFY, CALENDAR_EVENTS_READONLY, CALENDAR_EVENTS}
)


def classify_granted(
    requested: list[str], granted: frozenset[str]
) -> tuple[str | None, frozenset[str]]:
    """Check a token response's scopes against the request.

    Returns ``(problem, stored)``. ``problem`` is a safe description when the
    grant must be refused (a requested scope is missing — an unticked granular
    consent box — or an unrecognised extra appears); else ``None``. Google may
    merge scopes this client was granted earlier (e.g. ``gmail.modify`` from a
    previous login with ``HOOT_ALLOW_MAIL_MARK``) and identity scopes into the
    response: identity scopes are dropped, hoot's own known scopes are kept in
    ``stored`` so ``hoot status`` and the registry's over-scope checks see them
    (the write guard and registry still gate writes by config).
    """
    want = frozenset(requested)
    missing = sorted(want - granted)
    extra = granted - want - _IDENTITY_SCOPES
    unknown = extra - _KNOWN_GOOGLE_SCOPES
    if missing or unknown:
        return scope_mismatch(requested, want - frozenset(missing) | unknown), frozenset()
    return None, (granted - _IDENTITY_SCOPES)


def scope_mismatch(requested: list[str], granted: frozenset[str]) -> str | None:
    """``None`` if ``granted`` equals the requested set, else a safe description.

    Unticked granular-consent boxes show up as missing scopes; anything beyond
    the request is extra. Only well-formed Google scope names are echoed.
    """
    want = frozenset(requested)
    missing = sorted(want - granted)
    extra = granted - want
    if not missing and not extra:
        return None
    parts: list[str] = []
    if missing:
        parts.append("Missing: " + ", ".join(missing) + ".")
    if extra:
        named = sorted(s for s in extra if _SCOPE_NAME_RE.fullmatch(s))
        unnamed = len(extra) - len(named)
        listed = named + ([f"{unnamed} unrecognised scope(s)"] if unnamed else [])
        parts.append("Not requested: " + ", ".join(listed) + ".")
    return " ".join(parts)


def parse_redirect(url: str, redirect_uri: str, state: str) -> str:
    """Return the authorization code of a redirect URL, else ``login_failed``.

    Scheme, host, port and path must equal ``redirect_uri``; the query must hold
    exactly one ``state`` (constant-time compared) and exactly one of ``code`` /
    ``error``. ``error=`` is never echoed.
    """
    fail = AuthError("login_failed", provider=PROVIDER_GOOGLE)
    try:
        got = urlsplit(url.strip())
        want = urlsplit(redirect_uri)
        same = (
            got.scheme == want.scheme
            and got.netloc == want.netloc
            and got.hostname == want.hostname
            and got.port == want.port
            and got.path == want.path
            and got.username is None
            and got.password is None
            and not got.fragment
        )
        pairs = parse_qsl(got.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise fail from None
    if not same:
        raise fail from None
    counts: dict[str, int] = {}
    values: dict[str, str] = {}
    for key, value in pairs:
        counts[key] = counts.get(key, 0) + 1
        values[key] = value
    if counts.get("state") != 1:
        raise fail from None
    if not hmac.compare_digest(values["state"].encode(), state.encode()):
        raise fail from None
    if counts.get("code", 0) + counts.get("error", 0) != 1 or "error" in counts:
        raise fail from None
    code = values["code"]
    if not _CODE_RE.fullmatch(code):
        raise fail from None
    return code


# --- guarded HTTP ---------------------------------------------------------------


class _Guard(httpx2.AsyncBaseTransport):
    """Only the three Google auth requests of the ADR; everything else never leaves."""

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        self._inner = inner

    @staticmethod
    def _allowed(request: httpx2.Request) -> bool:
        url = str(request.url)
        if request.method == "GET":
            return url == PROFILE_URL
        if request.method != "POST":
            return False
        try:
            form = parse_qsl(request.content.decode("ascii"), strict_parsing=True)
        except (ValueError, UnicodeDecodeError):
            return False
        keys = [k for k, _ in form]
        if len(keys) != len(set(keys)):
            return False
        grant = dict(form).get("grant_type")
        if url == TOKEN_URL:
            if grant == "authorization_code":
                return set(keys) == _CODE_FORM
            if grant == "refresh_token":
                return set(keys) == _REFRESH_FORM
            return False
        return url == REVOKE_URL and keys == ["token"]

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if not self._allowed(request):
            raise AuthError("auth_failed", provider=PROVIDER_GOOGLE)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def _client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=_Guard(_transport_factory()),
        timeout=httpx2.Timeout(HTTP_TIMEOUT),
        follow_redirects=False,
        trust_env=False,
    )


@dataclass(frozen=True, slots=True)
class _TokenResponse:
    status: int
    body: dict[str, Any]


async def _post(http: httpx2.AsyncClient, url: str, form: dict[str, str]) -> _TokenResponse:
    try:
        response = await http.post(
            url,
            content=urlencode(form).encode("ascii"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    except AuthError:
        raise
    except Exception:
        raise AuthError("auth_failed", provider=PROVIDER_GOOGLE) from None
    try:
        body = response.json() if response.content else {}
    except ValueError:
        body = {}
    return _TokenResponse(response.status_code, body if isinstance(body, dict) else {})


def _expires_at(body: dict[str, Any]) -> int | None:
    raw = body.get("expires_in")
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 < raw <= 86400:
        return None
    return int(time.time()) + raw


def _nonempty(body: dict[str, Any], key: str) -> str | None:
    value = body.get(key)
    return value if isinstance(value, str) and value else None


async def _profile_email(http: httpx2.AsyncClient, access_token: str) -> str:
    try:
        response = await http.get(PROFILE_URL, headers={"Authorization": f"Bearer {access_token}"})
        body = response.json()
    except AuthError:
        raise
    except Exception:
        raise AuthError("login_failed", provider=PROVIDER_GOOGLE) from None
    email = body.get("emailAddress") if isinstance(body, dict) else None
    if response.status_code != 200 or not isinstance(email, str) or not _EMAIL_RE.match(email):
        raise AuthError("login_failed", provider=PROVIDER_GOOGLE)
    return email


async def _revoke(http: httpx2.AsyncClient, token: str) -> bool:
    try:
        result = await _post(http, REVOKE_URL, {"token": token})
    except AuthError:
        return False
    return result.status == 200


async def revoke(token: str) -> bool:
    """Best-effort revocation of a refresh/access token; True if Google confirmed."""
    async with _client() as http:
        return await _revoke(http, token)


# --- keyring entry --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Entry:
    refresh_token: str
    access_token: str
    expires_at: int
    scope: str
    email: str | None

    def __repr__(self) -> str:  # never show tokens
        return "_Entry(<redacted>)"

    def dump(self) -> str:
        return json.dumps(
            {
                "v": ENTRY_VERSION,
                "refresh_token": self.refresh_token,
                "access_token": self.access_token,
                "expires_at": self.expires_at,
                "scope": self.scope,
                "email": self.email,
            }
        )

    @property
    def granted(self) -> frozenset[str]:
        return frozenset(self.scope.split())


def _parse_entry(raw: str) -> _Entry:
    try:
        data = json.loads(raw)
    except ValueError:
        raise AuthError("auth_required", provider=PROVIDER_GOOGLE) from None
    if not isinstance(data, dict) or data.get("v") != ENTRY_VERSION:
        raise AuthError("auth_required", provider=PROVIDER_GOOGLE)
    refresh, access = data.get("refresh_token"), data.get("access_token")
    expires, scope, email = data.get("expires_at"), data.get("scope"), data.get("email")
    if (
        not isinstance(refresh, str)
        or not refresh
        or not isinstance(access, str)
        or isinstance(expires, bool)
        or not isinstance(expires, int)
        or not isinstance(scope, str)
        or not (email is None or isinstance(email, str))
    ):
        raise AuthError("auth_required", provider=PROVIDER_GOOGLE)
    return _Entry(refresh, access, expires, scope, email)


def _key(config: Config) -> str:
    client_id, _ = config.require_google()
    return store_key(client_id)


def _load(config: Config) -> _Entry | None:
    raw = store.load(_key(config), config.account, config.keyring_timeout)
    return None if raw is None else _parse_entry(raw)


def _err(code: str, config: Config, hint: str | None = None) -> AuthError:
    return AuthError(code, config.account, provider=PROVIDER_GOOGLE, hint=hint)


# --- login ----------------------------------------------------------------------


async def _await_redirect(
    listener: Listener, read_paste: Callable[[], str], timeout: float
) -> tuple[str, str]:
    """First of loopback callback / pasted URL: ``("loopback"|"paste", raw)``."""
    loop = asyncio.get_running_loop()
    pasted: asyncio.Future[str] = loop.create_future()
    stop = threading.Event()

    def _set(value: str) -> None:
        if not pasted.done():
            pasted.set_result(value)

    def _paste_loop() -> None:
        while not stop.is_set():
            try:
                text = read_paste()
            except Exception:  # no tty, EOF, ...: keep waiting for the loopback only
                return
            if stop.is_set():
                return
            if isinstance(text, str) and text.strip():
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(_set, text.strip())
                return

    # Daemon thread: getpass cannot be cancelled; it must not block interpreter exit.
    threading.Thread(target=_paste_loop, name="hoot-paste", daemon=True).start()
    callback = asyncio.ensure_future(listener.wait(timeout))
    try:
        async with asyncio.timeout(timeout):
            done, _ = await asyncio.wait({callback, pasted}, return_when=asyncio.FIRST_COMPLETED)
    except TimeoutError:
        raise AuthError("login_failed", provider=PROVIDER_GOOGLE) from None
    finally:
        stop.set()
        callback.cancel()
        if not pasted.done():
            pasted.cancel()
    first = callback if callback in done and not callback.cancelled() else pasted
    try:
        raw = first.result()
    except (TimeoutError, asyncio.CancelledError):
        raise AuthError("login_failed", provider=PROVIDER_GOOGLE) from None
    return ("loopback" if first is callback else "paste"), raw


async def login(
    config: Config,
    prompt: Callable[[str], None],
    read_paste: Callable[[], str],
    *,
    expect: str | None = None,
    open_browser: bool = False,
    timeout: float = LOGIN_TIMEOUT,
) -> str:
    """Interactive sign-in (CLI only). Returns the Gmail profile address.

    Nothing is stored on any failure; an ``--expect`` mismatch also revokes the
    fresh grant best-effort.
    """
    client_id, client_secret = config.require_google()
    scopes = request_scopes(config)
    key = store_key(client_id)
    await asyncio.to_thread(store.ensure_secure, config.keyring_timeout)  # fail closed first
    verifier, challenge = pkce_pair()
    state = new_state()
    hint = expect.strip() if expect is not None and expect.strip() else None
    async with Listener(state) as listener:
        redirect_uri = listener.redirect_uri
        url = build_auth_url(client_id, redirect_uri, scopes, state, challenge, login_hint=hint)
        prompt(
            "To sign in to Google, open this URL in a browser:\n"
            f"{url}\n"
            f"Waiting up to {int(timeout)} s for the redirect to {redirect_uri} "
            f"(from another machine: `ssh -L {listener.port}:127.0.0.1:{listener.port} <host>`, "
            "or paste the final URL from the browser's address bar below)."
        )
        if open_browser:
            with contextlib.suppress(Exception):  # the URL was printed; opening is a convenience
                webbrowser.open(url)
        source, raw = await _await_redirect(listener, read_paste, timeout)
    full = redirect_uri.rstrip("/") + raw if source == "loopback" else raw
    code = parse_redirect(full, redirect_uri, state)

    async with _client() as http:
        result = await _post(
            http,
            TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        body = result.body
        refresh = _nonempty(body, "refresh_token")
        access = _nonempty(body, "access_token")
        expires_at = _expires_at(body)
        scope = _nonempty(body, "scope")
        if result.status != 200 or not refresh or not access or not expires_at or not scope:
            if refresh:
                await _revoke(http, refresh)
            raise _err("login_failed", config)
        mismatch, granted_scopes = classify_granted(scopes, frozenset(scope.split()))
        if mismatch is not None:
            await _revoke(http, refresh)  # best-effort; nothing stored
            raise AuthError(
                "scope_mismatch", config.account, provider=PROVIDER_GOOGLE, detail=mismatch
            )
        scope = " ".join(sorted(granted_scopes))
        try:
            email = await _profile_email(http, access)
        except AuthError:
            await _revoke(http, refresh)
            raise _err("login_failed", config) from None
        if expect is not None and email.casefold() != expect.strip().casefold():
            await _revoke(http, refresh)  # best-effort; nothing stored
            raise _err("account_mismatch", config)
    entry = _Entry(refresh, access, expires_at, scope, email)
    await asyncio.to_thread(store.save, key, config.account, entry.dump(), config.keyring_timeout)
    return email


# --- logout / refresh / status --------------------------------------------------


async def logout(config: Config) -> tuple[bool, bool]:
    """Revoke best-effort, then delete the entry (and index row): ``(removed, revoked)``.

    Revoking first means a keyring delete failure never leaves a live grant
    behind silently; a revoke failure still deletes (the CLI then points at
    the permissions page).
    """
    key = _key(config)
    try:
        entry = await asyncio.to_thread(_load, config)
    except AuthError as exc:
        if exc.code != "auth_required":  # keyring problems: do not pretend
            raise
        entry = None  # corrupt entry: still delete it, nothing to revoke
    revoked = False
    if entry is not None:
        revoked = await revoke(entry.refresh_token)
    removed = await asyncio.to_thread(store.delete, key, config.account, config.keyring_timeout)
    return removed, revoked


def _lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOCKS.get(loop)
    if lock is None:
        lock = _LOCKS[loop] = asyncio.Lock()
    return lock


async def _refresh(config: Config, entry: _Entry) -> _Entry:
    client_id, client_secret = config.require_google()
    async with _client() as http:
        result = await _post(
            http,
            TOKEN_URL,
            {
                "grant_type": "refresh_token",
                "refresh_token": entry.refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
    body = result.body
    if result.status != 200:
        if result.status in (400, 401) and body.get("error") == "invalid_grant":
            raise _err("auth_required", config, hint="google_refresh")
        raise _err("auth_failed", config)
    access = _nonempty(body, "access_token")
    expires_at = _expires_at(body)
    if not access or not expires_at:
        raise _err("auth_failed", config)
    return _Entry(
        refresh_token=_nonempty(body, "refresh_token") or entry.refresh_token,  # rotation
        access_token=access,
        expires_at=expires_at,
        scope=_nonempty(body, "scope") or entry.scope,
        email=entry.email,
    )


async def get_access_token(config: Config) -> str:
    """Cached access token, refreshed (under the per-loop lock) if it expires within 60 s."""
    key = _key(config)
    async with _lock():
        try:
            entry = await asyncio.to_thread(_load, config)
        except AuthError as exc:
            raise _err(exc.code, config) from None
        if entry is None:
            raise _err("auth_required", config)
        if entry.access_token and entry.expires_at - time.time() > REFRESH_MARGIN:
            return entry.access_token
        fresh = await _refresh(config, entry)
        # Cross-process race (two `hoot serve`, or a re-login meanwhile): the lock is
        # per event loop only, so re-read and keep whichever entry is newer.
        try:
            current = await asyncio.to_thread(_load, config)
        except AuthError as exc:
            raise _err(exc.code, config) from None
        if current is None:  # logged out meanwhile: never resurrect the entry
            raise _err("auth_required", config)
        if current != entry and (
            current.refresh_token != entry.refresh_token or current.expires_at >= fresh.expires_at
        ):
            return fresh.access_token  # the stored entry is newer: leave it untouched
        try:  # write back only if the entry still exists (logout race)
            await asyncio.to_thread(
                store.save,
                key,
                config.account,
                fresh.dump(),
                config.keyring_timeout,
                update_index=False,
            )
        except AuthError as exc:
            raise _err(exc.code, config) from None
        return fresh.access_token


def granted_scopes(config: Config) -> frozenset[str]:
    """Scopes from the stored token-response ``scope`` (tokens are never decoded)."""
    try:
        entry = _load(config)
    except AuthError as exc:
        raise _err(exc.code, config) from None
    return frozenset() if entry is None else entry.granted


@dataclass(frozen=True, slots=True)
class GoogleStatus:
    username: str | None
    granted_scopes: frozenset[str]
    expires_at: datetime | None
    warnings: tuple[str, ...]


MODIFY_WARNING: Final = (
    "gmail.modify is granted: besides mark_read/move_messages it also allows composing, "
    "SENDING and trashing mail. hoot only ever sends the exact mark read/unread and "
    "configured-label move requests, but anyone holding this token could send mail as "
    "you. Enable HOOT_ALLOW_MAIL_MARK / HOOT_ALLOW_MAIL_MOVE only where needed; revoke at "
    f"{PERMISSIONS_URL}"
)


def status(config: Config) -> GoogleStatus:
    """Address, granted scopes, access-token expiry and warnings (reads the entry only)."""
    try:
        entry = _load(config)
    except AuthError as exc:
        raise _err(exc.code, config) from None
    granted = frozenset() if entry is None else entry.granted
    expires_at: datetime | None = None
    if entry is not None:
        try:
            expires_at = datetime.fromtimestamp(entry.expires_at, UTC)
        except (ValueError, OverflowError, OSError):
            expires_at = None
    login_cmd = "hoot login --provider google" + (
        f" --account {config.account}" if config.account else ""
    )
    warnings: list[str] = []
    if config.allow_calendar_write:
        warnings.append(
            "HOOT_ALLOW_CALENDAR_WRITE is set but write tools are not available in v1; "
            "the flag has no effect."
        )
    if config.allow_mail_move and not config.mail_move_folders:
        warnings.append(
            f"{ENV_ALLOW_MAIL_MOVE} is set but {ENV_MAIL_MOVE_FOLDERS} is empty, so "
            "move_messages is unavailable."
        )
    enabled = enabled_capabilities(config)
    if granted and not gmail_modify_granted(granted):
        for env, tool, on in (
            (ENV_ALLOW_MAIL_MARK, "mark_read", CAP_MAIL_MARK in enabled),
            (ENV_ALLOW_MAIL_MOVE, "move_messages", CAP_MAIL_MOVE in enabled),
        ):
            if on:
                warnings.append(
                    f"{env} is set but gmail.modify is not granted, so {tool} is "
                    f"unavailable; run `{login_cmd}` (with the flag set) to re-consent."
                )
    if gmail_modify_granted(granted):
        warnings.append(MODIFY_WARNING)
    allowed = capability_scopes(enabled, PROVIDER_GOOGLE)
    excess = sorted(granted - allowed)
    if excess:
        warnings.append(
            f"Granted scopes exceed enabled capabilities ({', '.join(excess)}). "
            f"{FLAGS_HINT} Otherwise review or revoke access at {PERMISSIONS_URL}"
        )
    return GoogleStatus(
        username=None if entry is None else entry.email,
        granted_scopes=granted,
        expires_at=expires_at,
        warnings=tuple(warnings),
    )


def known_accounts(config: Config) -> list[str]:
    return store.list_accounts(_key(config), config.keyring_timeout)


def has_legacy_entry(config: Config) -> bool:
    return store.load(_key(config), None, config.keyring_timeout) is not None


def index_unreadable(config: Config) -> bool:
    return store.index_unreadable(_key(config), config.keyring_timeout)
