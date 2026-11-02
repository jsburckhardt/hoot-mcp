"""Fakes for Google auth tests: fake Google endpoints (httpx2.MockTransport) and helpers.

No real network: only 127.0.0.1 sockets (the loopback listener) are allowed.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx2
import keyring
import pytest
from keyring.backend import KeyringBackend

import hoot.auth.store as store
import hoot.google.oauth as oauth
from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_MODIFY, GMAIL_READONLY, Config

G_CLIENT_ID = "123456789012-abcdefghijklmnop0123456789abcdef.apps.googleusercontent.com"
G_SECRET = "GOCSPX-FAKEsecretFAKEsecret0123"  # noqa: S105 - fake
AUTH_CODE = "4/0FAKEauthCODEfake-0123456789"
ACCESS = "ya29.FAKE-ACCESS-TOKEN-a1b2"
REFRESH = "1//FAKE-REFRESH-TOKEN-c3d4"
NEW_ACCESS = "ya29.FAKE-ACCESS-TOKEN-NEW-e5f6"
NEW_REFRESH = "1//FAKE-REFRESH-TOKEN-NEW-g7h8"
EMAIL = "user@example.com"
READ_SCOPE = f"{GMAIL_READONLY} {CALENDAR_EVENTS_READONLY}"
MODIFY_SCOPE = f"{GMAIL_MODIFY} {CALENDAR_EVENTS_READONLY}"
SECRETS = (G_SECRET, AUTH_CODE, ACCESS, REFRESH, NEW_ACCESS, NEW_REFRESH)
KEY = f"google:{G_CLIENT_ID}"


class MemoryKeyring(KeyringBackend):
    """In-memory backend; allowlisted only via the ``mem_keyring`` fixture."""

    priority = 10

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        del self.store[(service, username)]


MEMORY_KEYRING = f"{MemoryKeyring.__module__}.{MemoryKeyring.__qualname__}"


@dataclass
class FakeGoogle:
    """Programmable fake of oauth2.googleapis.com and the Gmail profile endpoint."""

    token_status: int = 200
    token_body: dict[str, Any] = field(
        default_factory=lambda: {
            "access_token": ACCESS,
            "refresh_token": REFRESH,
            "expires_in": 3599,
            "scope": READ_SCOPE,
            "token_type": "Bearer",
        }
    )
    refresh_status: int = 200
    refresh_body: dict[str, Any] = field(
        default_factory=lambda: {
            "access_token": NEW_ACCESS,
            "expires_in": 3599,
            "scope": READ_SCOPE,
            "token_type": "Bearer",
        }
    )
    profile_status: int = 200
    profile_email: str = EMAIL
    revoke_status: int = 200
    fail_network: bool = False
    used_codes: set[str] = field(default_factory=set)
    requests: list[tuple[str, str, dict[str, str]]] = field(default_factory=list)
    on_refresh: Callable[[], object] | None = None

    def forms(self, url: str) -> list[dict[str, str]]:
        return [f for m, u, f in self.requests if u == url]

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        form = dict(parse_qsl(request.content.decode())) if request.content else {}
        self.requests.append((request.method, url, form))
        if self.fail_network:
            raise httpx2.ConnectError("boom")
        if url == oauth.PROFILE_URL:
            if request.headers.get("Authorization") not in (
                f"Bearer {ACCESS}",
                f"Bearer {NEW_ACCESS}",
            ):
                return httpx2.Response(401, json={"error": {"code": 401}})
            return httpx2.Response(
                self.profile_status, json={"emailAddress": self.profile_email, "historyId": "0"}
            )
        if url == oauth.REVOKE_URL:
            return httpx2.Response(self.revoke_status, json={})
        if url == oauth.TOKEN_URL and form.get("grant_type") == "authorization_code":
            code = form["code"]
            if code in self.used_codes:  # authorization codes are single use
                return httpx2.Response(400, json={"error": "invalid_grant"})
            self.used_codes.add(code)
            return httpx2.Response(self.token_status, json=self.token_body)
        if url == oauth.TOKEN_URL and form.get("grant_type") == "refresh_token":
            if self.on_refresh is not None:
                self.on_refresh()
            return httpx2.Response(self.refresh_status, json=self.refresh_body)
        return httpx2.Response(404)


def gconfig(**kw: Any) -> Config:
    base: dict[str, Any] = {
        "provider": "google",
        "google_client_id": G_CLIENT_ID,
        "google_client_secret": G_SECRET,
        "keyring_timeout": 2.0,
    }
    base.update(kw)
    return Config(**base)


def entry(
    *,
    access: str = ACCESS,
    refresh: str = REFRESH,
    expires_in: int = 3600,
    scope: str = READ_SCOPE,
    email: str | None = EMAIL,
) -> str:
    return json.dumps(
        {
            "v": 1,
            "refresh_token": refresh,
            "access_token": access,
            "expires_at": int(time.time()) + expires_in,
            "scope": scope,
            "email": email,
        }
    )


def http_get(port: int, target: str, *, host: str | None = None, method: str = "GET") -> str:
    """Minimal raw HTTP request to the loopback listener; returns the status line."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        hdr = host if host is not None else f"127.0.0.1:{port}"
        sock.sendall(f"{method} {target} HTTP/1.1\r\nHost: {hdr}\r\n\r\n".encode())
        data = b""
        while chunk := sock.recv(4096):
            data += chunk
    return data.split(b"\r\n", 1)[0].decode()


def url_params(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


class PromptCapture:
    """``prompt`` callback: records text and exposes the auth URL to other threads."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.ready = threading.Event()
        self.url = ""

    def __call__(self, text: str) -> None:
        self.texts.append(text)
        for line in text.splitlines():
            if line.startswith(oauth.AUTH_ENDPOINT):
                self.url = line
        self.ready.set()

    @property
    def params(self) -> dict[str, str]:
        return url_params(self.url)

    @property
    def redirect_uri(self) -> str:
        return self.params["redirect_uri"]

    @property
    def port(self) -> int:
        return int(urlsplit(self.redirect_uri).port or 0)


def no_paste() -> str:
    raise EOFError


# --- fixtures ------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow sockets to 127.0.0.1 only (the listener); everything else fails."""
    real_connect = socket.socket.connect
    real_create = socket.create_connection
    real_gai = socket.getaddrinfo

    def connect(self: socket.socket, address: Any) -> None:
        if not (isinstance(address, tuple) and address[0] == "127.0.0.1"):
            raise RuntimeError("network access in tests")
        real_connect(self, address)

    def create(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
        if address[0] != "127.0.0.1":
            raise RuntimeError("network access in tests")
        return real_create(address, *args, **kwargs)

    def gai(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host != "127.0.0.1":
            raise RuntimeError("network access in tests")
        return real_gai(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", create)
    monkeypatch.setattr(socket, "getaddrinfo", gai)


@pytest.fixture(autouse=True)
def keyring_idle() -> Iterator[None]:
    yield
    assert store._BUSY.acquire(timeout=10), "keyring worker still busy"
    store._BUSY.release()


@pytest.fixture(autouse=True)
def no_browser(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url))
    return opened


@pytest.fixture
def mem_keyring(monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryKeyring]:
    monkeypatch.setattr(store, "ALLOWED_BACKENDS", store.ALLOWED_BACKENDS | {MEMORY_KEYRING})
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()
    monkeypatch.setattr(oauth, "_transport_factory", lambda: httpx2.MockTransport(fake.handler))
    return fake
