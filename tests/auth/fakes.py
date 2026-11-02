"""Fakes for auth tests: in-memory keyring, a fake MSAL app and a stub HTTP client."""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qs

import keyring
import msal  # type: ignore[import-untyped]
import pytest
from keyring.backend import KeyringBackend

import hoot.auth.core as core
import hoot.auth.store as store
from hoot.config import Config

CLIENT_ID = "00000000-0000-0000-0000-000000000001"
ACCESS_TOKEN = "SECRET-ACCESS-TOKEN-7f3a"  # noqa: S105 - fake
REFRESH_TOKEN = "SECRET-REFRESH-TOKEN-91bc"  # noqa: S105 - fake
USER_CODE = "ABCD-EFGH"
VERIFICATION_URI = "https://www.microsoft.com/link"
USERNAME = "user@example.com"
CONSUMERS_TID = "9188040d-6c67-4c5b-b112-36a304b66dad"
TOKEN_ENDPOINT = f"https://login.microsoftonline.com/{CONSUMERS_TID}/oauth2/v2.0/token"
DEFAULT_SCOPE = "Mail.Read Calendars.Read openid profile offline_access"


class MemoryKeyring(KeyringBackend):
    """In-memory backend; allowlisted only via the ``mem_keyring`` fixture."""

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


MEMORY_KEYRING = f"{MemoryKeyring.__module__}.{MemoryKeyring.__qualname__}"


def b64(obj: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def id_token(uid: str = "uid-1", username: str = USERNAME) -> str:
    claims = {
        "preferred_username": username,
        "oid": f"oid-{uid}",
        "tid": CONSUMERS_TID,
        "iss": f"https://login.microsoftonline.com/{CONSUMERS_TID}/v2.0",
        "aud": CLIENT_ID,
        "sub": f"sub-{uid}",
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    return ".".join([b64({"alg": "none"}), b64(claims), ""])


def token_response(
    *,
    scope: str = DEFAULT_SCOPE,
    expires_in: int = 3600,
    access_token: str = ACCESS_TOKEN,
    uid: str = "uid-1",
    username: str = USERNAME,
) -> dict[str, Any]:
    return {
        "access_token": access_token,
        "refresh_token": REFRESH_TOKEN,
        "id_token": id_token(uid, username),
        "client_info": b64({"uid": uid, "utid": CONSUMERS_TID}),
        "expires_in": expires_in,
        "scope": scope,
        "token_type": "Bearer",
    }


def seed_cache(cache: msal.SerializableTokenCache, **kwargs: Any) -> None:
    """Populate a real MSAL cache the way a token response would."""
    response = token_response(**kwargs)
    cache.add(
        {
            "client_id": CLIENT_ID,
            "scope": response["scope"].split(),
            "token_endpoint": TOKEN_ENDPOINT,
            "response": response,
        }
    )


class FakeMSAL:
    """Controls the behaviour of every fake app built by ``core._build_app``."""

    def __init__(self) -> None:
        self.silent_mode = "cache"  # cache | refresh | none | error | raise | odd
        self.silent_error = "invalid_grant"
        self.silent_delay = 0.0
        self.refreshes = 0
        self.refresh_token_value: str | None = None  # access token a refresh returns
        self.before_refresh: Callable[[], object] | None = None  # e.g. a racing logout
        self.silent_calls = 0
        self.active = 0
        self.max_active = 0
        self.flow_ok = True
        self.flow_scopes: list[str] | None = None
        self.silent_scopes: list[str] | None = None
        self.device_result: dict[str, Any] | None = None
        self.device_uid = "uid-1"
        self.built: list[dict[str, Any]] = []
        self._guard = threading.Lock()

    def build(self, client_id: str, cache: msal.SerializableTokenCache) -> FakeApp:
        self.built.append({"client_id": client_id, "accounts_at_build": _accounts(cache)})
        return FakeApp(self, cache)


def _accounts(cache: msal.SerializableTokenCache) -> int:
    return len(list(cache.search(msal.TokenCache.CredentialType.ACCOUNT)))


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
        seed_cache(self.cache, uid=self.ctl.device_uid)
        return {
            "access_token": ACCESS_TOKEN,
            "refresh_token": REFRESH_TOKEN,
            "scope": DEFAULT_SCOPE,
            "id_token_claims": {"preferred_username": USERNAME},
        }

    def acquire_token_silent(self, scopes: list[str], account: dict[str, Any]) -> Any:
        ctl = self.ctl
        with ctl._guard:
            ctl.silent_calls += 1
            ctl.silent_scopes = list(scopes)
            ctl.active += 1
            ctl.max_active = max(ctl.max_active, ctl.active)
        try:
            if ctl.silent_delay:
                time.sleep(ctl.silent_delay)
            mode = ctl.silent_mode
            if mode == "none":
                return None
            if mode == "odd":
                return "not a dict"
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
            if ctl.before_refresh is not None:
                ctl.before_refresh()
            # A real refresh keeps the signed-in account: same uid and username.
            uid = str(account.get("home_account_id", "uid-1.x")).split(".")[0]
            username = str(account.get("username", USERNAME))
            token = ctl.refresh_token_value or ACCESS_TOKEN
            seed_cache(self.cache, uid=uid, username=username, access_token=token)
            return {"access_token": token, "scope": DEFAULT_SCOPE, "expires_in": 3600}
        finally:
            with ctl._guard:
                ctl.active -= 1


# --- stub HTTP client for a REAL msal.PublicClientApplication --------------------


class StubResponse:
    def __init__(self, status_code: int, body: dict[str, Any]) -> None:
        self.status_code = status_code
        self.text = json.dumps(body)
        self.headers: dict[str, str] = {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class StubHttp:
    """Answers the exact URLs msal 1.39.0 calls for the consumers authority.

    Any other request is recorded in ``unhandled`` and fails the test.
    """

    HOST = "https://login.microsoftonline.com"

    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []
        self.unhandled: list[str] = []
        self.grants: list[str] = []
        self.token_responses: list[dict[str, Any]] = []
        self.device_scope = ""

    def _openid(self) -> dict[str, Any]:
        base = f"{self.HOST}/{CONSUMERS_TID}"
        return {
            "issuer": f"{base}/v2.0",
            "authorization_endpoint": f"{base}/oauth2/v2.0/authorize",
            "token_endpoint": f"{base}/oauth2/v2.0/token",
            "device_authorization_endpoint": f"{base}/oauth2/v2.0/devicecode",
        }

    def get(self, url: str, params: Any = None, headers: Any = None, **kw: Any) -> StubResponse:
        self.requests.append(("GET", url))
        if url == f"{self.HOST}/consumers/v2.0/.well-known/openid-configuration":
            return StubResponse(200, self._openid())
        if url == f"{self.HOST}/common/discovery/instance":
            host = "login.microsoftonline.com"
            return StubResponse(
                200,
                {
                    "tenant_discovery_endpoint": "unused",
                    "metadata": [
                        {"preferred_network": host, "preferred_cache": host, "aliases": [host]}
                    ],
                },
            )
        self.unhandled.append(f"GET {url}")
        return StubResponse(404, {"error": "unhandled"})

    def post(
        self, url: str, params: Any = None, data: Any = None, headers: Any = None, **kw: Any
    ) -> StubResponse:
        self.requests.append(("POST", url))
        form = data if isinstance(data, dict) else parse_qs(data or "")
        form = {k: v[0] if isinstance(v, list) else v for k, v in form.items()}
        endpoints = self._openid()
        if url == endpoints["device_authorization_endpoint"]:
            self.device_scope = str(form.get("scope", ""))
            return StubResponse(
                200,
                {
                    "device_code": "dc-1",
                    "user_code": USER_CODE,
                    "verification_uri": VERIFICATION_URI,
                    "expires_in": 900,
                    "interval": 0,
                    "message": "enter the code",
                },
            )
        if url == endpoints["token_endpoint"]:
            self.grants.append(str(form.get("grant_type")))
            if not self.token_responses:
                self.unhandled.append(f"POST {url} (no canned response)")
                return StubResponse(400, {"error": "invalid_request"})
            return StubResponse(200, self.token_responses.pop(0))
        self.unhandled.append(f"POST {url}")
        return StubResponse(404, {"error": "unhandled"})

    def close(self) -> None:
        pass


# --- fixtures ----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any attempt to open a network connection from auth tests."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("network access in tests")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(autouse=True)
def keyring_idle() -> Iterator[None]:
    """Each test starts and ends with no keyring call in flight."""
    yield
    assert store._BUSY.acquire(timeout=10), "keyring worker still busy"
    store._BUSY.release()


@pytest.fixture
def allow_memory_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "ALLOWED_BACKENDS", store.ALLOWED_BACKENDS | {MEMORY_KEYRING})


@pytest.fixture
def mem_keyring(allow_memory_keyring: None) -> Iterator[MemoryKeyring]:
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


def signed_in(backend: MemoryKeyring, *, uids: tuple[str, ...] = ("uid-1",), **kwargs: Any) -> None:
    cache = msal.SerializableTokenCache()
    for uid in uids:
        seed_cache(cache, uid=uid, **kwargs)
    backend.store[("hoot-mcp", CLIENT_ID)] = cache.serialize()
