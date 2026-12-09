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
    CAP_MAIL_MOVE,
    CAPABILITY_SCOPES,
    ENV_ALLOW_MAIL_MARK,
    ENV_ALLOW_MAIL_MOVE,
    ENV_MAIL_MOVE_FOLDERS,
    FLAGS_HINT,
    MAIL_READWRITE_CAPS,
    PROVIDER_GOOGLE,
    PROVIDER_MICROSOFT,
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


def _is_google(config: Config) -> bool:
    if config.provider == PROVIDER_GOOGLE:
        return True
    if config.provider != PROVIDER_MICROSOFT:
        raise ConfigError("unknown provider")
    return False


def request_scopes(config: Config) -> list[str]:
    """Scopes to request: MSAL (minus reserved ones) or Google (provider dispatch)."""
    if _is_google(config):
        from hoot.google import oauth

        return oauth.request_scopes(config)
    scopes = required_scopes(enabled_capabilities(config)) - RESERVED_SCOPES
    if not scopes:
        raise ConfigError("no capability with a Graph scope is enabled")
    return sorted(scopes)


def mail_mark_granted(granted: frozenset[str], provider: str = PROVIDER_MICROSOFT) -> bool:
    """True if ``granted`` includes the ``mail.mark`` scope of ``provider``.

    Microsoft: ``Mail.ReadWrite`` (normalised, any case); Google: exactly ``gmail.modify``.
    The same scope also gates ``move_messages`` (mail.move) on both providers; the name
    is historical (Google side: :func:`hoot.google.oauth.gmail_modify_granted`).
    """
    if provider == PROVIDER_GOOGLE:
        from hoot.google import oauth

        return oauth.mail_mark_granted(granted)
    wanted = CAPABILITY_SCOPES[CAP_MAIL_MARK].lower()
    return any(s.lower() == wanted for s in granted)


def _silent_config(config: Config, granted: frozenset[str]) -> Config:
    """Config for silent refresh: never ask for a scope the cache was not granted.

    With ``HOOT_ALLOW_MAIL_MARK`` or ``HOOT_ALLOW_MAIL_MOVE`` set (both need
    ``Mail.ReadWrite``, ``MAIL_READWRITE_CAPS``) but no ``Mail.ReadWrite`` consent yet,
    refresh with the read-only scopes so read tools keep working until re-login.
    """
    # Microsoft-only path (Google refresh lives in hoot.google.oauth): say so explicitly.
    if enabled_capabilities(config) & MAIL_READWRITE_CAPS and not mail_mark_granted(
        granted, provider=PROVIDER_MICROSOFT
    ):
        return replace(config, allow_mail_mark=False, allow_mail_move=False)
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
            raise AuthError(exc.code, account, provider=exc.provider, hint=exc.hint) from None

    return wrapper


@_named
def login(
    config: Config,
    prompt: Callable[[str], None],
    expect: str | None = None,
    *,
    read_paste: Callable[[], str] | None = None,
    open_browser: bool = False,
) -> str | None:
    """Sign in ``config.account`` (provider dispatch); returns the signed-in address.

    Google: loopback + PKCE (``hoot.google.oauth.login``); ``read_paste`` reads a
    pasted redirect URL (no echo), ``open_browser`` opens the URL. Microsoft
    ignores both.
    """
    if _is_google(config):
        from hoot.google import oauth

        def _no_paste() -> str:
            raise EOFError

        return asyncio.run(
            oauth.login(
                config,
                prompt,
                read_paste or _no_paste,
                expect=expect,
                open_browser=open_browser,
            )
        )
    return _login_msal(config, prompt, expect)


def _login_msal(config: Config, prompt: Callable[[str], None], expect: str | None) -> str | None:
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


@_named
def logout_detail(config: Config) -> tuple[bool, bool | None]:
    """``(removed, revoked)``: Microsoft never revokes (``None``, see CONSENT_URL);
    Google revokes the grant best-effort after removing the entry (D2).
    """
    if _is_google(config):
        from hoot.google import oauth

        removed, revoked = asyncio.run(oauth.logout(config))
        return removed, revoked
    return store.delete(config.require_client_id(), config.account, config.keyring_timeout), None


def logout(config: Config) -> bool:
    """Remove the keyring entry of ``config.account`` only (and its index row).

    Microsoft does not revoke consent (see CONSENT_URL); Google revokes best-effort.
    """
    return logout_detail(config)[0]


def consent_url(config: Config) -> str:
    """Where the user can review/revoke the app's access for ``config.provider``."""
    if _is_google(config):
        from hoot.google import oauth

        return oauth.PERMISSIONS_URL
    return CONSENT_URL


def known_accounts(config: Config) -> list[str]:
    """Named accounts recorded in the non-secret keyring index (sorted)."""
    if _is_google(config):
        from hoot.google import oauth

        return oauth.known_accounts(config)
    return store.list_accounts(config.require_client_id(), config.keyring_timeout)


def has_legacy_entry(config: Config) -> bool:
    """True if the v0.1 default (no ``--account``) entry exists.

    Presence check only: the loaded cache is compared with None and dropped at
    once, never parsed, kept or returned.
    """
    if _is_google(config):
        from hoot.google import oauth

        return oauth.has_legacy_entry(config)
    return store.load(config.require_client_id(), None, config.keyring_timeout) is not None


def index_unreadable(config: Config) -> bool:
    """True if the account index exists but is corrupt/empty (named entries may exist)."""
    if _is_google(config):
        from hoot.google import oauth

        return oauth.index_unreadable(config)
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
    if _is_google(config):
        from hoot.google import oauth

        return await oauth.get_access_token(config)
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
    # now=0: MSAL's search skips (and deletes) expired access tokens, but an expired
    # entry's ``target`` is still the record of the consented scopes (#48).
    entries = list(cache.search(msal.TokenCache.CredentialType.ACCESS_TOKEN, query=query, now=0))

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
    themselves are opaque and never decoded. Google: the stored response ``scope``.
    """
    if _is_google(config):
        from hoot.google import oauth

        return oauth.granted_scopes(config)
    cache = _load_cache(config)
    return _granted(_newest_access_token(cache, config.require_client_id()))


@_named
def status(config: Config) -> AuthStatus:
    """Account, granted scopes, token expiry and warnings; reads the cache only."""
    if _is_google(config):
        from hoot.google import oauth

        st = oauth.status(config)
        return AuthStatus(st.username, st.granted_scopes, st.expires_at, st.warnings)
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
    login_cmd = f"hoot login --account {config.account}" if config.account else "hoot login"
    if config.allow_mail_move and not config.mail_move_folders:
        warnings.append(
            f"{ENV_ALLOW_MAIL_MOVE} is set but {ENV_MAIL_MOVE_FOLDERS} is empty, so "
            "move_messages is unavailable."
        )
    flagged = [
        (env, tool)
        for env, tool, on in (
            (ENV_ALLOW_MAIL_MARK, "mark_read", config.allow_mail_mark),
            (ENV_ALLOW_MAIL_MOVE, "move_messages", CAP_MAIL_MOVE in enabled_capabilities(config)),
        )
        if on
    ]
    if granted and not mail_mark_granted(granted):
        for env, tool in flagged:
            warnings.append(
                f"{env} is set but Mail.ReadWrite is not granted, so {tool} "
                f"is unavailable; run `{login_cmd}` (with the flag set) to re-consent."
            )
    allowed = {s.lower() for s in capability_scopes(enabled_capabilities(config)) | RESERVED_SCOPES}
    excess = sorted(s for s in granted if s.lower() not in allowed)
    if excess:
        warnings.append(
            f"Granted scopes exceed enabled capabilities ({', '.join(excess)}); "
            f"{FLAGS_HINT} Otherwise review or revoke consent at {CONSENT_URL}"
        )
    return AuthStatus(
        username=username, granted_scopes=granted, expires_at=expires_at, warnings=tuple(warnings)
    )
