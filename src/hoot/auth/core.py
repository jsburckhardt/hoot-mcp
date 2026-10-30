"""MSAL device-code login, silent token acquisition, status and logout.

See docs/architecture/core-components/CC-auth.md. Token material never leaves
this module except as the return value of :func:`get_access_token`; it is never
logged, printed or put into exception messages.
"""

from __future__ import annotations

import asyncio
import functools
import weakref
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Final

import msal  # type: ignore[import-untyped]

from hoot.auth import store
from hoot.auth.errors import AuthError
from hoot.config import (
    CAP_MAIL_MARK,
    CAPABILITY_SCOPES,
    ENV_ALLOW_MAIL_MARK,
    Config,
    ConfigError,
    capability_scopes,
    enabled_capabilities,
    required_scopes,
)

AUTHORITY: Final = "https://login.microsoftonline.com/consumers"
GRAPH_PREFIX: Final = "https://graph.microsoft.com/"
CONSENT_URL: Final = "https://account.live.com/consent/Manage"
# MSAL adds these itself and raises ValueError if they are passed explicitly
# (ClientApplication._decorate_scope in msal 1.39.0).
RESERVED_SCOPES: Final = frozenset({"offline_access", "openid", "profile"})
# Silent-acquisition errors that only a new interactive sign-in can fix.
_REAUTH_ERRORS: Final = frozenset({"invalid_grant", "interaction_required", "consent_required"})

# In-process only: one lock per event loop. There is no cross-process file lock.
_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


@dataclass(frozen=True, slots=True)
class AuthStatus:
    username: str | None
    granted_scopes: frozenset[str]
    expires_at: datetime | None
    warnings: tuple[str, ...]


def request_scopes(config: Config) -> list[str]:
    """Scopes passed to MSAL: enabled-capability scopes minus MSAL-reserved ones."""
    scopes = required_scopes(enabled_capabilities(config)) - RESERVED_SCOPES
    if not scopes:
        raise ConfigError("no capability with a Graph scope is enabled")
    return sorted(scopes)


def mail_mark_granted(granted: frozenset[str]) -> bool:
    """True if ``granted`` (normalised, any case) includes the ``mail.mark`` scope."""
    wanted = CAPABILITY_SCOPES[CAP_MAIL_MARK].lower()
    return any(s.lower() == wanted for s in granted)


def _silent_config(config: Config, granted: frozenset[str]) -> Config:
    """Config for silent refresh: never ask for a scope the cache was not granted.

    With ``HOOT_ALLOW_MAIL_MARK`` set but no ``Mail.ReadWrite`` consent yet, refresh
    with the read-only scopes so read tools keep working until re-login.
    """
    if config.allow_mail_mark and not mail_mark_granted(granted):
        return replace(config, allow_mail_mark=False)
    return config


def _build_app(client_id: str, cache: msal.SerializableTokenCache) -> Any:
    """Construct the MSAL app. Tests replace this with a fake (no network)."""
    return msal.PublicClientApplication(
        client_id,
        authority=AUTHORITY,
        token_cache=cache,
        enable_pii_log=False,
    )


def _load_cache(config: Config) -> msal.SerializableTokenCache:
    cache = msal.SerializableTokenCache()
    data = store.load(config.require_client_id(), config.account, config.keyring_timeout)
    if data:
        try:
            cache.deserialize(data)
        except Exception:
            raise AuthError("auth_required") from None
    return cache


def _save_if_changed(config: Config, cache: msal.SerializableTokenCache) -> None:
    if cache.has_state_changed:
        # Only if the entry still exists (checked in the same keyring call):
        # a refresh racing `hoot logout` must not resurrect it -> auth_required.
        store.save(
            config.require_client_id(),
            config.account,
            cache.serialize(),
            config.keyring_timeout,
            update_index=False,  # refresh: touch only this account's entry
        )


def _normalise(scope: str) -> str:
    if scope.lower().startswith(GRAPH_PREFIX):
        return scope[len(GRAPH_PREFIX) :]
    return scope


def _select_account(accounts: list[Any]) -> Any:
    """Exactly one cached account is supported; none or several -> ``auth_required``."""
    if len(accounts) != 1:
        raise AuthError("auth_required")
    return accounts[0]


def _named[**P, T](fn: Callable[P, T]) -> Callable[P, T]:
    """Re-raise ``AuthError`` naming ``config.account`` (first argument)."""

    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return fn(*args, **kwargs)
        except AuthError as exc:
            config = args[0]
            account = config.account if isinstance(config, Config) else None
            if account is None or exc.account is not None:
                raise
            raise AuthError(exc.code, account) from None

    return wrapper


@_named
def login(config: Config, prompt: Callable[[str], None], expect: str | None = None) -> str | None:
    """Run the device code flow for ``config.account``. ``prompt`` gets only URI + code.

    Starts from an empty cache, so a new sign-in replaces the previous sign-in of
    THAT account only. With ``expect``, the signed-in username must equal it
    (case-insensitive) or ``account_mismatch`` is raised and nothing is stored.
    Returns the signed-in username (if MSAL reports one).
    """
    client_id = config.require_client_id()
    scopes = request_scopes(config)
    store.ensure_secure(config.keyring_timeout)  # fail closed before any network call
    cache = msal.SerializableTokenCache()
    app = _build_app(client_id, cache)
    try:
        flow = app.initiate_device_flow(scopes=scopes)
    except Exception:
        raise AuthError("auth_failed") from None
    uri = flow.get("verification_uri")
    code = flow.get("user_code")
    if not isinstance(uri, str) or not isinstance(code, str):
        raise AuthError("login_failed")
    prompt(f"To sign in, open {uri} and enter the code {code}")
    try:
        result = app.acquire_token_by_device_flow(flow)
    except Exception:
        raise AuthError("auth_failed") from None
    if not isinstance(result, dict) or "access_token" not in result:
        raise AuthError("login_failed")
    claims = result.get("id_token_claims") or {}
    raw = claims.get("preferred_username") if isinstance(claims, dict) else None
    username = raw if isinstance(raw, str) else None
    if expect is not None and (
        username is None or username.casefold() != expect.strip().casefold()
    ):
        raise AuthError("account_mismatch")  # before any keyring write
    store.save(client_id, config.account, cache.serialize(), config.keyring_timeout)
    return username


def logout(config: Config) -> bool:
    """Remove the keyring entry of ``config.account`` only (and its index row).

    Does not revoke consent (see CONSENT_URL).
    """
    return store.delete(config.require_client_id(), config.account, config.keyring_timeout)


def known_accounts(config: Config) -> list[str]:
    """Named accounts recorded in the non-secret keyring index (sorted)."""
    return store.list_accounts(config.require_client_id(), config.keyring_timeout)


def has_legacy_entry(config: Config) -> bool:
    """True if the v0.1 default (no ``--account``) entry exists.

    Presence check only: the loaded cache is compared with None and dropped at
    once, never parsed, kept or returned.
    """
    return store.load(config.require_client_id(), None, config.keyring_timeout) is not None


def index_unreadable(config: Config) -> bool:
    """True if the account index exists but is corrupt/empty (named entries may exist)."""
    return store.index_unreadable(config.require_client_id(), config.keyring_timeout)


@_named
def _acquire_silent(config: Config) -> str:
    client_id = config.require_client_id()
    request_scopes(config)  # config errors first, as before
    cache = _load_cache(config)
    app = _build_app(client_id, cache)
    try:
        granted = _granted(_newest_access_token(cache, client_id))
        scopes = request_scopes(_silent_config(config, granted))
        account = _select_account(list(app.get_accounts()))
        result = app.acquire_token_silent(scopes, account=account)
    except AuthError:
        raise
    except Exception:
        raise AuthError("auth_failed") from None
    if result is None:  # no usable refresh token
        raise AuthError("auth_required")
    if not isinstance(result, dict):
        raise AuthError("auth_failed")
    token = result.get("access_token")
    if not isinstance(token, str):
        if result.get("error") in _REAUTH_ERRORS:
            raise AuthError("auth_required")
        raise AuthError("auth_failed")
    _save_if_changed(config, cache)
    return token


def _lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _LOCKS.get(loop)
    if lock is None:
        lock = _LOCKS[loop] = asyncio.Lock()
    return lock


async def get_access_token(config: Config) -> str:
    """Silent acquisition only (never interactive); serialised by one lock per loop."""
    async with _lock():
        return await asyncio.to_thread(_acquire_silent, config)


def _newest_access_token(cache: msal.SerializableTokenCache, client_id: str) -> Any | None:
    """Newest AccessToken entry of the single cached account (``None`` if signed out)."""
    accounts = list(cache.search(msal.TokenCache.CredentialType.ACCOUNT))
    if not accounts:
        return None
    account = _select_account(accounts)
    query = {
        "client_id": client_id,
        "home_account_id": account.get("home_account_id"),
        "environment": account.get("environment"),
        "realm": account.get("realm"),
    }
    entries = list(cache.search(msal.TokenCache.CredentialType.ACCESS_TOKEN, query=query))

    def key(entry: Any) -> tuple[int, int]:
        out = []
        for field in ("cached_at", "expires_on"):
            try:
                out.append(int(entry.get(field, "")))
            except (TypeError, ValueError):
                out.append(0)
        return out[0], out[1]

    return max(entries, key=key) if entries else None


def _granted(entry: Any | None) -> frozenset[str]:
    target = entry.get("target") if entry is not None else None
    if not isinstance(target, str):
        return frozenset()
    return frozenset(_normalise(s) for s in target.split())


@_named
def granted_scopes(config: Config) -> frozenset[str]:
    """Scopes Microsoft granted, from the newest cached token-response ``scope``.

    MSAL stores the response ``scope`` as the AccessToken entry ``target``; tokens
    themselves are opaque and never decoded.
    """
    cache = _load_cache(config)
    return _granted(_newest_access_token(cache, config.require_client_id()))


@_named
def status(config: Config) -> AuthStatus:
    """Account, granted scopes, token expiry and warnings; reads the cache only."""
    client_id = config.require_client_id()
    cache = _load_cache(config)
    accounts = list(cache.search(msal.TokenCache.CredentialType.ACCOUNT))
    username: str | None = None
    if accounts:
        raw = _select_account(accounts).get("username")
        username = raw if isinstance(raw, str) else None

    entry = _newest_access_token(cache, client_id)
    granted = _granted(entry)
    expires_at: datetime | None = None
    if entry is not None:
        try:
            expires_at = datetime.fromtimestamp(int(entry.get("expires_on", "")), UTC)
        except (TypeError, ValueError, OverflowError, OSError):
            expires_at = None

    warnings: list[str] = []
    if config.allow_calendar_write:
        warnings.append(
            "HOOT_ALLOW_CALENDAR_WRITE is set but write tools are not available in v1; "
            "the flag has no effect."
        )
    if config.allow_mail_mark and granted and not mail_mark_granted(granted):
        login_cmd = f"hoot login --account {config.account}" if config.account else "hoot login"
        warnings.append(
            f"{ENV_ALLOW_MAIL_MARK} is set but Mail.ReadWrite is not granted, so mark_read "
            f"is unavailable; run `{login_cmd}` (with the flag set) to re-consent."
        )
    allowed = {s.lower() for s in capability_scopes(enabled_capabilities(config)) | RESERVED_SCOPES}
    excess = sorted(s for s in granted if s.lower() not in allowed)
    if excess:
        warnings.append(
            f"Granted scopes exceed enabled capabilities ({', '.join(excess)}); "
            f"review or revoke consent at {CONSENT_URL}"
        )
    return AuthStatus(
        username=username, granted_scopes=granted, expires_at=expires_at, warnings=tuple(warnings)
    )
