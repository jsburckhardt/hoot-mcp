"""Fakes for auth tests: in-memory secure keyring and a fake MSAL app (no network)."""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import keyring
import msal  # type: ignore[import-untyped]
import pytest
from keyring.backend import KeyringBackend

import hoot.auth.core as core
from hoot.config import Config

CLIENT_ID = "00000000-0000-0000-0000-000000000001"
ACCESS_TOKEN = "SECRET-ACCESS-TOKEN-7f3a"  # noqa: S105 - fake
REFRESH_TOKEN = "SECRET-REFRESH-TOKEN-91bc"  # noqa: S105 - fake
USER_CODE = "ABCD-EFGH"
VERIFICATION_URI = "https://www.microsoft.com/link"
USERNAME = "user@example.com"
TOKEN_ENDPOINT = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"  # noqa: S105
DEFAULT_SCOPE = "Mail.Read Calendars.Read openid profile offline_access"


class MemoryKeyring(KeyringBackend):
    """Secure-looking in-memory backend for tests."""

    priority = 10

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.store: dict[tuple[str, str], str] = {}
        self.writes = 0

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.writes += 1
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        del self.store[(service, username)]


def _b64(obj: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def seed_cache(
    cache: msal.SerializableTokenCache,
    *,
    scope: str = DEFAULT_SCOPE,
    expires_in: int = 3600,
    access_token: str = ACCESS_TOKEN,
) -> None:
    """Populate a real MSAL cache the way a token response would."""
    id_token = ".".join(
        [
            _b64({"alg": "none"}),
            _b64(
                {
                    "preferred_username": USERNAME,
                    "oid": "oid-1",
                    "tid": "9188040d-6c67-4c5b-b112-36a304b66dad",
                    "iss": "https://login.microsoftonline.com/9188040d/v2.0",
                    "aud": CLIENT_ID,
                    "sub": "sub-1",
                }
            ),
            "",
        ]
    )
    cache.add(
        {
            "client_id": CLIENT_ID,
            "scope": scope.split(),
            "token_endpoint": TOKEN_ENDPOINT,
            "response": {
                "access_token": access_token,
                "refresh_token": REFRESH_TOKEN,
                "id_token": id_token,
                "client_info": _b64({"uid": "uid-1", "utid": "9188040d"}),
                "expires_in": expires_in,
                "scope": scope,
                "token_type": "Bearer",
            },
        }
    )


class FakeMSAL:
    """Controls the behaviour of every fake app built by ``core._build_app``."""

    def __init__(self) -> None:
        self.silent_mode = "cache"  # cache | refresh | none | error | raise
        self.silent_error = "invalid_grant"
        self.silent_delay = 0.0
        self.refreshes = 0
        self.silent_calls = 0
        self.active = 0
        self.max_active = 0
        self.flow_ok = True
        self.flow_scopes: list[str] | None = None
        self.device_result: dict[str, Any] | None = None
        self.built: list[dict[str, Any]] = []
        self._guard = threading.Lock()

    def build(self, client_id: str, cache: msal.SerializableTokenCache) -> FakeApp:
        self.built.append({"client_id": client_id})
        return FakeApp(self, cache)


class FakeApp:
    def __init__(self, ctl: FakeMSAL, cache: msal.SerializableTokenCache) -> None:
        self.ctl = ctl
        self.cache = cache

    def get_accounts(self) -> list[dict[str, Any]]:
        return list(self.cache.search(msal.TokenCache.CredentialType.ACCOUNT))

    def initiate_device_flow(self, scopes: list[str]) -> dict[str, Any]:
        self.ctl.flow_scopes = scopes
        if not self.ctl.flow_ok:
            return {"error": "invalid_client", "error_description": ACCESS_TOKEN}
        return {"user_code": USER_CODE, "verification_uri": VERIFICATION_URI, "device_code": "dc"}

    def acquire_token_by_device_flow(self, flow: dict[str, Any]) -> dict[str, Any]:
        if self.ctl.device_result is not None:
            return self.ctl.device_result
        seed_cache(self.cache)
        return {
            "access_token": ACCESS_TOKEN,
            "refresh_token": REFRESH_TOKEN,
            "scope": DEFAULT_SCOPE,
            "id_token_claims": {"preferred_username": USERNAME},
        }

    def acquire_token_silent(
        self, scopes: list[str], account: dict[str, Any]
    ) -> dict[str, Any] | None:
        ctl = self.ctl
        with ctl._guard:
            ctl.silent_calls += 1
            ctl.active += 1
            ctl.max_active = max(ctl.max_active, ctl.active)
        try:
            if ctl.silent_delay:
                time.sleep(ctl.silent_delay)
            mode = ctl.silent_mode
            if mode == "none":
                return None
            if mode == "error":
                return {"error": ctl.silent_error, "error_description": f"bad {REFRESH_TOKEN}"}
            if mode == "raise":
                raise RuntimeError(f"network down {ACCESS_TOKEN}")
            fresh = [
                e
                for e in self.cache.search(msal.TokenCache.CredentialType.ACCESS_TOKEN)
                if int(e["expires_on"]) > time.time() + 300
            ]
            if mode == "cache" and fresh:
                return {"access_token": fresh[0]["secret"], "expires_in": 3000}
            ctl.refreshes += 1
            seed_cache(self.cache)
            return {"access_token": ACCESS_TOKEN, "scope": DEFAULT_SCOPE, "expires_in": 3600}
        finally:
            with ctl._guard:
                ctl.active -= 1


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any attempt to open a network connection from auth tests."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network access in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def mem_keyring() -> Iterator[MemoryKeyring]:
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture
def fake_msal(monkeypatch: pytest.MonkeyPatch) -> FakeMSAL:
    ctl = FakeMSAL()
    monkeypatch.setattr(core, "_build_app", ctl.build)
    return ctl


@pytest.fixture
def config() -> Config:
    return Config(client_id=CLIENT_ID, keyring_timeout=0.5)


def signed_in(
    backend: MemoryKeyring, *, scope: str = DEFAULT_SCOPE, expires_in: int = 3600
) -> None:
    cache = msal.SerializableTokenCache()
    seed_cache(cache, scope=scope, expires_in=expires_in)
    backend.store[("hoot-mcp", CLIENT_ID)] = cache.serialize()
