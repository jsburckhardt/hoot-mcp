"""Provider dispatch in hoot.auth and provider-aware AuthError messages (#42)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

import hoot.auth as auth
import hoot.google.oauth as oauth
from hoot.auth.errors import MESSAGES, AuthError
from hoot.config import Config, ConfigError

G_ID = "123456789012-abcdefghijklmnop0123456789abcdef.apps.googleusercontent.com"
GCFG = Config(provider="google", google_client_id=G_ID, google_client_secret="GOCSPX-FAKE1234")  # noqa: S106


def test_get_access_token_dispatches_to_google(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(config: Config) -> str:
        return "tok"

    monkeypatch.setattr(oauth, "get_access_token", fake)
    assert asyncio.run(auth.get_access_token(GCFG)) == "tok"


@pytest.mark.parametrize(
    ("name", "result"),
    [
        ("granted_scopes", frozenset({"x"})),
        ("known_accounts", ["a"]),
        ("has_legacy_entry", True),
        ("index_unreadable", False),
    ],
)
def test_sync_dispatch(monkeypatch: pytest.MonkeyPatch, name: str, result: Any) -> None:
    monkeypatch.setattr(oauth, name, lambda config: result)
    assert getattr(auth, name)(GCFG) == result


def test_microsoft_never_touches_google(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise AssertionError("google path used")

    for name in ("granted_scopes", "known_accounts", "status", "login", "logout"):
        monkeypatch.setattr(oauth, name, boom)
    with pytest.raises(ConfigError, match="HOOT_CLIENT_ID"):
        auth.granted_scopes(Config())


def test_unknown_provider_is_config_error() -> None:
    with pytest.raises(ConfigError):
        auth.granted_scopes(Config(provider="yahoo"))


def test_auth_error_microsoft_messages_unchanged() -> None:
    for code, text in MESSAGES.items():
        assert str(AuthError(code)) == text
    assert "`hoot login --account work`" in str(AuthError("auth_required", "work"))


def test_auth_error_google_wording() -> None:
    err = AuthError("account_mismatch", provider="google")
    assert "Google" in str(err) and "Microsoft" not in str(err)
    assert "hoot login --provider google" in str(AuthError("auth_required", provider="google"))


def test_auth_error_unknown_provider_and_hint_fall_back() -> None:
    err = AuthError("auth_required", provider="x", hint="evil text")
    assert err.provider == "microsoft" and err.hint is None
    assert str(err) == MESSAGES["auth_required"]


def test_named_wrapper_keeps_provider_and_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(config: Config) -> frozenset[str]:
        raise AuthError("auth_required", provider="google", hint="google_refresh")

    monkeypatch.setattr(oauth, "granted_scopes", fail)
    from dataclasses import replace

    with pytest.raises(AuthError) as exc:
        auth.granted_scopes(replace(GCFG, account="gmail"))
    assert exc.value.provider == "google" and exc.value.hint == "google_refresh"
    assert exc.value.account == "gmail" and "7 days" in str(exc.value)
