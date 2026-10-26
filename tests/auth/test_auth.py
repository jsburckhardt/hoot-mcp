from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, ClassVar

import keyring
import msal  # type: ignore[import-untyped]
import pytest
from keyring.backends import chainer, fail, null

import hoot.auth.core as core
from auth.fakes import (
    ACCESS_TOKEN,
    CLIENT_ID,
    REFRESH_TOKEN,
    USER_CODE,
    USERNAME,
    VERIFICATION_URI,
    FakeMSAL,
    MemoryKeyring,
    signed_in,
)
from hoot.auth import (
    AUTHORITY,
    CONSENT_URL,
    SERVICE,
    AuthError,
    get_access_token,
    granted_scopes,
    is_secure_backend,
    login,
    logout,
    request_scopes,
    status,
)
from hoot.config import Config

SECRETS = (ACCESS_TOKEN, REFRESH_TOKEN)


def _assert_no_secrets(*texts: str) -> None:
    for text in texts:
        for secret in SECRETS:
            assert secret not in text


@pytest.fixture(autouse=True)
def _debug_logs(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    caplog.set_level(logging.DEBUG)
    yield
    _assert_no_secrets(caplog.text)


# --- scopes / app construction -------------------------------------------------


def test_request_scopes_exclude_msal_reserved(config: Config) -> None:
    assert request_scopes(config) == ["Calendars.Read", "Mail.Read"]


def test_request_scopes_ignore_inert_write_flag() -> None:
    cfg = Config(client_id=CLIENT_ID, allow_calendar_write=True)
    assert "Calendars.ReadWrite" not in request_scopes(cfg)


def test_msal_rejects_reserved_scopes_explicitly() -> None:
    # Unbound call on a stand-in: constructing a real app would hit the network.
    stub = SimpleNamespace(_exclude_scopes=frozenset())
    with pytest.raises(ValueError, match="reserved"):
        msal.ClientApplication._decorate_scope(stub, ["Mail.Read", "offline_access"])
    decorated = msal.ClientApplication._decorate_scope(stub, ["Mail.Read"])
    assert {"offline_access", "openid", "profile"} <= set(decorated)


def test_build_app_uses_consumers_authority_and_no_pii(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_pca(client_id: str, **kwargs: Any) -> str:
        seen.update(kwargs, client_id=client_id)
        return "app"

    monkeypatch.setattr(msal, "PublicClientApplication", fake_pca)
    cache = msal.SerializableTokenCache()
    assert core._build_app(CLIENT_ID, cache) == "app"
    assert seen == {
        "client_id": CLIENT_ID,
        "authority": "https://login.microsoftonline.com/consumers",
        "token_cache": cache,
        "enable_pii_log": False,
    }
    assert seen["authority"] == AUTHORITY


# --- keyring backend policy ----------------------------------------------------


class PlaintextKeyring(MemoryKeyring):
    pass


class EmptyChainer(chainer.ChainerBackend):
    backends: ClassVar[list[object]] = []


@pytest.mark.parametrize(
    "backend",
    [fail.Keyring(), null.Keyring(), PlaintextKeyring(), EmptyChainer()],  # type: ignore[no-untyped-call]
    ids=["fail", "null", "plaintext", "empty-chainer"],
)
def test_insecure_backends_refused(backend: object, config: Config, fake_msal: FakeMSAL) -> None:
    assert not is_secure_backend(backend)  # type: ignore[arg-type]
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)  # type: ignore[arg-type]
    try:
        for call in (
            lambda: login(config, lambda _m: None),
            lambda: status(config),
            lambda: logout(config),
        ):
            with pytest.raises(AuthError) as exc:
                call()
            assert exc.value.code == "keyring_insecure"
        assert fake_msal.flow_scopes is None  # failed before any MSAL call
    finally:
        keyring.set_keyring(previous)


def test_chainer_policy() -> None:
    class Mixed(chainer.ChainerBackend):
        backends: ClassVar[list[MemoryKeyring]] = [MemoryKeyring(), PlaintextKeyring()]

    class Good(chainer.ChainerBackend):
        backends: ClassVar[list[MemoryKeyring]] = [MemoryKeyring()]

    assert not is_secure_backend(Mixed())  # type: ignore[no-untyped-call]
    assert is_secure_backend(Good())  # type: ignore[no-untyped-call]
    assert is_secure_backend(MemoryKeyring())


class HangingKeyring(MemoryKeyring):
    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()

    def get_password(self, service: str, username: str) -> str | None:
        self.release.wait(10)
        return None


def test_keyring_timeout_is_auth_required(config: Config, fake_msal: FakeMSAL) -> None:
    backend = HangingKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    try:
        with pytest.raises(AuthError) as exc:
            asyncio.run(get_access_token(config))
        assert exc.value.code == "auth_required"
    finally:
        backend.release.set()
        keyring.set_keyring(previous)


class BrokenKeyring(MemoryKeyring):
    def get_password(self, service: str, username: str) -> str | None:
        raise RuntimeError(f"locked {ACCESS_TOKEN}")


def test_keyring_error_is_auth_required_without_detail(config: Config) -> None:
    previous = keyring.get_keyring()
    keyring.set_keyring(BrokenKeyring())
    try:
        with pytest.raises(AuthError) as exc:
            status(config)
        assert exc.value.code == "auth_required"
        assert exc.value.__cause__ is None
        _assert_no_secrets(str(exc.value))
    finally:
        keyring.set_keyring(previous)


# --- login / logout --------------------------------------------------------------


def test_login_device_flow_stores_cache_only_in_keyring(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    prompts: list[str] = []
    assert login(config, prompts.append) == USERNAME
    assert fake_msal.flow_scopes == ["Calendars.Read", "Mail.Read"]
    assert len(prompts) == 1
    assert VERIFICATION_URI in prompts[0] and USER_CODE in prompts[0]
    _assert_no_secrets(*prompts)
    assert list(mem_keyring.store) == [(SERVICE, CLIENT_ID)]
    assert mem_keyring.writes == 1


def test_login_flow_error_is_fixed_message(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    fake_msal.flow_ok = False
    with pytest.raises(AuthError) as exc:
        login(config, lambda _m: None)
    assert exc.value.code == "login_failed"
    _assert_no_secrets(str(exc.value))
    assert mem_keyring.writes == 0


def test_login_result_error(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    fake_msal.device_result = {"error": "authorization_declined", "error_description": ACCESS_TOKEN}
    with pytest.raises(AuthError) as exc:
        login(config, lambda _m: None)
    assert exc.value.code == "login_failed"
    _assert_no_secrets(str(exc.value))


def test_login_requires_client_id(fake_msal: FakeMSAL, mem_keyring: MemoryKeyring) -> None:
    from hoot.config import ConfigError

    with pytest.raises(ConfigError):
        login(Config(), lambda _m: None)


def test_logout_deletes_entry(config: Config, mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring)
    assert logout(config) is True
    assert mem_keyring.store == {}
    assert logout(config) is False


# --- silent acquisition ----------------------------------------------------------


def test_get_access_token_from_cache_no_write_back(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    assert asyncio.run(get_access_token(config)) == ACCESS_TOKEN
    assert fake_msal.refreshes == 0
    assert mem_keyring.writes == 0


def test_get_access_token_refresh_writes_back(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, expires_in=60)  # within MSAL's 5 min window -> refresh
    assert asyncio.run(get_access_token(config)) == ACCESS_TOKEN
    assert fake_msal.refreshes == 1
    assert mem_keyring.writes == 1


def test_get_access_token_not_signed_in(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"
    assert fake_msal.silent_calls == 0


@pytest.mark.parametrize("error", ["invalid_grant", "interaction_required"])
def test_silent_errors_map_to_auth_required(
    error: str, config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "error"
    fake_msal.silent_error = error
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"
    _assert_no_secrets(str(exc.value), repr(exc.value))


def test_silent_none_maps_to_auth_required(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "none"
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"


def test_msal_exception_is_sanitised(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "raise"
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_failed"
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
    _assert_no_secrets(str(exc.value))


def test_concurrent_calls_serialised_single_refresh(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, expires_in=60)
    fake_msal.silent_delay = 0.05

    async def run() -> list[str]:
        return await asyncio.gather(*(get_access_token(config) for _ in range(5)))

    assert asyncio.run(run()) == [ACCESS_TOKEN] * 5
    assert fake_msal.max_active == 1
    assert fake_msal.refreshes == 1
    assert mem_keyring.writes == 1


def test_lock_works_across_event_loops(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    for _ in range(2):
        assert asyncio.run(get_access_token(config)) == ACCESS_TOKEN


# --- granted scopes / status ------------------------------------------------------


def test_granted_scopes_from_cached_result(config: Config, mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring, scope="https://graph.microsoft.com/Mail.Read Calendars.Read openid")
    assert granted_scopes(config) == frozenset({"Mail.Read", "Calendars.Read", "openid"})


def test_status_not_signed_in(config: Config, mem_keyring: MemoryKeyring) -> None:
    st = status(config)
    assert st.username is None
    assert st.granted_scopes == frozenset()
    assert st.expires_at is None
    assert st.warnings == ()


def test_status_signed_in(config: Config, mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring)
    st = status(config)
    assert st.username == USERNAME
    assert "Mail.Read" in st.granted_scopes
    assert st.expires_at is not None
    assert st.warnings == ()
    _assert_no_secrets(repr(st))


def test_status_warns_inert_write_flag(mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring)
    st = status(Config(client_id=CLIENT_ID, allow_calendar_write=True))
    assert len(st.warnings) == 1
    assert "HOOT_ALLOW_CALENDAR_WRITE" in st.warnings[0]


def test_status_warns_excess_scopes(config: Config, mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring, scope="Mail.Read Calendars.Read Calendars.ReadWrite offline_access")
    st = status(config)
    assert len(st.warnings) == 1
    assert "Calendars.ReadWrite" in st.warnings[0]
    assert CONSENT_URL in st.warnings[0]


def test_corrupt_cache_is_auth_required(config: Config, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, CLIENT_ID)] = "not json"
    with pytest.raises(AuthError) as exc:
        status(config)
    assert exc.value.code == "auth_required"


def test_auth_error_unknown_code_falls_back() -> None:
    assert AuthError("whatever").code == "auth_failed"
