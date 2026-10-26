"""MSAL device-code login, silent token acquisition, status and logout.

See docs/architecture/core-components/CC-auth.md. Token material never leaves
this module except as the return value of :func:`get_access_token`; it is never
logged, printed or put into exception messages.
"""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

import msal  # type: ignore[import-untyped]

from hoot.auth import store
from hoot.auth.errors import AuthError
from hoot.config import Config, enabled_capabilities, required_scopes

AUTHORITY: Final = "https://login.microsoftonline.com/consumers"
GRAPH_PREFIX: Final = "https://graph.microsoft.com/"
CONSENT_URL: Final = "https://account.live.com/consent/Manage"
# MSAL adds these itself and raises ValueError if they are passed explicitly
# (ClientApplication._decorate_scope in msal 1.39.0).
RESERVED_SCOPES: Final = frozenset({"offline_access", "openid", "profile"})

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
    return sorted(scopes)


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
    data = store.load(config.require_client_id(), config.keyring_timeout)
    if data:
        try:
            cache.deserialize(data)
        except Exception:
            raise AuthError("auth_required") from None
    return cache


def _save_if_changed(config: Config, cache: msal.SerializableTokenCache) -> None:
    if cache.has_state_changed:
        store.save(config.require_client_id(), cache.serialize(), config.keyring_timeout)


def _normalise(scope: str) -> str:
    if scope.lower().startswith(GRAPH_PREFIX):
        return scope[len(GRAPH_PREFIX) :]
    return scope


def _cached_access_tokens(cache: msal.SerializableTokenCache, client_id: str) -> list[Any]:
    return list(
        cache.search(msal.TokenCache.CredentialType.ACCESS_TOKEN, query={"client_id": client_id})
    )


def login(config: Config, prompt: Callable[[str], None]) -> str | None:
    """Run the device code flow. ``prompt`` receives only the URI + user code text.

    Returns the signed-in username (if MSAL reports one).
    """
    client_id = config.require_client_id()
    cache = _load_cache(config)  # fails closed early if the keyring is insecure
    app = _build_app(client_id, cache)
    try:
        flow = app.initiate_device_flow(scopes=request_scopes(config))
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
    _save_if_changed(config, cache)
    claims = result.get("id_token_claims") or {}
    username = claims.get("preferred_username") if isinstance(claims, dict) else None
    return username if isinstance(username, str) else None


def logout(config: Config) -> bool:
    """Remove the keyring entry. Does not revoke consent (see CONSENT_URL)."""
    return store.delete(config.require_client_id(), config.keyring_timeout)


def _acquire_silent(config: Config) -> str:
    client_id = config.require_client_id()
    cache = _load_cache(config)
    app = _build_app(client_id, cache)
    try:
        accounts = app.get_accounts()
        if not accounts:
            raise AuthError("auth_required")
        result = app.acquire_token_silent(request_scopes(config), account=accounts[0])
    except AuthError:
        raise
    except Exception:
        raise AuthError("auth_failed") from None
    # None (no refresh token) or an error dict (invalid_grant, interaction_required, ...)
    if not isinstance(result, dict) or not isinstance(result.get("access_token"), str):
        raise AuthError("auth_required")
    _save_if_changed(config, cache)
    token: str = result["access_token"]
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


def granted_scopes(config: Config) -> frozenset[str]:
    """Scopes Microsoft granted, from MSAL's cached token-response ``scope``.

    MSAL stores the response ``scope`` as the AccessToken entry ``target``; tokens
    themselves are opaque and never decoded.
    """
    cache = _load_cache(config)
    return _granted_from_cache(cache, config.require_client_id())


def _granted_from_cache(cache: msal.SerializableTokenCache, client_id: str) -> frozenset[str]:
    scopes: set[str] = set()
    for entry in _cached_access_tokens(cache, client_id):
        target = entry.get("target")
        if isinstance(target, str):
            scopes.update(_normalise(s) for s in target.split())
    return frozenset(scopes)


def status(config: Config) -> AuthStatus:
    """Account, granted scopes, token expiry and warnings; reads the cache only."""
    client_id = config.require_client_id()
    cache = _load_cache(config)
    accounts = list(cache.search(msal.TokenCache.CredentialType.ACCOUNT))
    username: str | None = None
    if accounts:
        raw = accounts[0].get("username")
        username = raw if isinstance(raw, str) else None

    granted = _granted_from_cache(cache, client_id)
    expiries: list[int] = []
    for entry in _cached_access_tokens(cache, client_id):
        try:
            expiries.append(int(entry.get("expires_on", "")))
        except (TypeError, ValueError):
            continue
    expires_at = datetime.fromtimestamp(max(expiries), UTC) if expiries else None

    warnings: list[str] = []
    if config.allow_calendar_write:
        warnings.append(
            "HOOT_ALLOW_CALENDAR_WRITE is set but write tools are not available in v1; "
            "the flag has no effect."
        )
    allowed = {s.lower() for s in required_scopes(enabled_capabilities(config)) | RESERVED_SCOPES}
    excess = sorted(s for s in granted if s.lower() not in allowed)
    if excess:
        warnings.append(
            f"Granted scopes exceed enabled capabilities ({', '.join(excess)}); "
            f"review or revoke consent at {CONSENT_URL}"
        )
    return AuthStatus(
        username=username, granted_scopes=granted, expires_at=expires_at, warnings=tuple(warnings)
    )
