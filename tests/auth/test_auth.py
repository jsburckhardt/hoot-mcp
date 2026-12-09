from __future__ import annotations

import asyncio
import functools
import logging
import threading
import time
from collections.abc import Iterator
from typing import Any, ClassVar

import keyring
import msal  # type: ignore[import-untyped]
import pytest
from keyring.backend import KeyringBackend
from keyring.backends import chainer, fail, null

import hoot.auth.core as core
import hoot.auth.store as store
from auth.fakes import (
    ACCESS_TOKEN,
    CLIENT_ID,
    REFRESH_TOKEN,
    USER_CODE,
    USERNAME,
    VERIFICATION_URI,
    FakeMSAL,
    MemoryKeyring,
    StubHttp,
    seed_cache,
    signed_in,
    token_response,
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
from hoot.auth.errors import MESSAGES
from hoot.config import Config, ConfigError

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


@pytest.fixture
def use_keyring() -> Iterator[Any]:
    previous = keyring.get_keyring()

    def _set(backend: KeyringBackend) -> None:
        keyring.set_keyring(backend)

    yield _set
    keyring.set_keyring(previous)


# --- scopes / app construction -------------------------------------------------


def test_request_scopes_exclude_msal_reserved(config: Config) -> None:
    assert request_scopes(config) == ["Calendars.Read", "Mail.Read"]


def test_request_scopes_ignore_inert_write_flag() -> None:
    cfg = Config(client_id=CLIENT_ID, allow_calendar_write=True)
    assert "Calendars.ReadWrite" not in request_scopes(cfg)


def test_empty_request_scopes_is_config_error_before_device_flow(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, monkeypatch: Any
) -> None:
    monkeypatch.setattr(core, "enabled_capabilities", lambda cfg: frozenset())
    with pytest.raises(ConfigError):
        login(config, lambda _m: None)
    assert fake_msal.flow_scopes is None
    assert fake_msal.built == []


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


# --- keyring backend allowlist ---------------------------------------------------


class PlaintextKeyring(MemoryKeyring):
    pass


class EmptyChainer(chainer.ChainerBackend):
    backends: ClassVar[list[object]] = []


class UnknownKeyring(MemoryKeyring):
    """Third-party backend that claims a high priority."""

    priority = 99


def _with_members(monkeypatch: pytest.MonkeyPatch, members: list[object]) -> object:
    monkeypatch.setattr(chainer.ChainerBackend, "backends", property(lambda self: members))
    return chainer.ChainerBackend()  # type: ignore[no-untyped-call]


@pytest.mark.parametrize(
    "backend",
    [
        fail.Keyring(),  # type: ignore[no-untyped-call]
        null.Keyring(),  # type: ignore[no-untyped-call]
        PlaintextKeyring(),
        EmptyChainer(),  # type: ignore[no-untyped-call]
        UnknownKeyring(),
    ],
    ids=["fail", "null", "plaintext", "chainer-subclass", "unknown-priority-99"],
)
def test_non_allowlisted_backends_refused(
    backend: KeyringBackend, config: Config, fake_msal: FakeMSAL, use_keyring: Any
) -> None:
    assert float(UnknownKeyring.priority) > 0
    assert not is_secure_backend(backend)
    use_keyring(backend)
    for call in (
        lambda: login(config, lambda _m: None),
        lambda: status(config),
        lambda: logout(config),
    ):
        with pytest.raises(AuthError) as exc:
            call()
        assert exc.value.code == "keyring_insecure"
    assert fake_msal.flow_scopes is None  # failed before any MSAL call


def test_allowlist_is_exact_classes() -> None:
    assert {
        "keyring.backends.SecretService.Keyring",
        "keyring.backends.libsecret.Keyring",
        "keyring.backends.macOS.Keyring",
    } == store.ALLOWED_BACKENDS
    from keyring.backends import SecretService, Windows, libsecret, macOS

    for cls in (SecretService.Keyring, libsecret.Keyring, macOS.Keyring):
        assert is_secure_backend(cls())

    class Sub(SecretService.Keyring):
        pass

    assert not is_secure_backend(Sub())  # type: ignore[no-untyped-call]
    assert not is_secure_backend(Windows.WinVaultKeyring())  # type: ignore[no-untyped-call]


def test_env_override_to_other_backend_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "auth.fakes.MemoryKeyring")  # priority 10
    from keyring.core import load_env

    backend = load_env()
    assert backend is not None
    assert not is_secure_backend(backend)


def test_chainer_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    from keyring.backends import SecretService, libsecret

    good = [SecretService.Keyring(), libsecret.Keyring()]  # type: ignore[no-untyped-call]
    assert is_secure_backend(_with_members(monkeypatch, good))  # type: ignore[arg-type]
    mixed = [SecretService.Keyring(), UnknownKeyring()]  # type: ignore[no-untyped-call]
    assert not is_secure_backend(_with_members(monkeypatch, mixed))  # type: ignore[arg-type]
    assert not is_secure_backend(_with_members(monkeypatch, []))  # type: ignore[arg-type]


# --- keyring timeouts / errors ---------------------------------------------------


class HangingKeyring(MemoryKeyring):
    def __init__(self) -> None:
        super().__init__()
        self.release = threading.Event()
        self.entered = threading.Event()

    def get_password(self, service: str, username: str) -> str | None:
        self.entered.set()
        self.release.wait(10)
        return None


def test_keyring_hang_then_second_call_fails_fast(
    config: Config, fake_msal: FakeMSAL, use_keyring: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"{HangingKeyring.__module__}.{HangingKeyring.__qualname__}"
    monkeypatch.setattr(store, "ALLOWED_BACKENDS", store.ALLOWED_BACKENDS | {name})
    backend = HangingKeyring()
    use_keyring(backend)
    try:
        with pytest.raises(AuthError) as exc:
            asyncio.run(get_access_token(config))
        assert exc.value.code == "keyring_unavailable"
        started = time.monotonic()
        with pytest.raises(AuthError) as exc2:
            store.save(CLIENT_ID, None, "newer", config.keyring_timeout)
        assert exc2.value.code == "keyring_unavailable"
        assert time.monotonic() - started < 0.2  # fail fast, not another timeout
        assert backend.writes == 0  # the newer write never ran (no stale ordering)
    finally:
        backend.release.set()


def test_hanging_get_keyring_is_keyring_unavailable(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()

    def hang() -> KeyringBackend:
        release.wait(10)
        return MemoryKeyring()

    monkeypatch.setattr(keyring, "get_keyring", hang)
    try:
        with pytest.raises(AuthError) as exc:
            status(config)
        assert exc.value.code == "keyring_unavailable"
    finally:
        release.set()


class BrokenKeyring(MemoryKeyring):
    def get_password(self, service: str, username: str) -> str | None:
        raise RuntimeError(f"locked {ACCESS_TOKEN}")

    def set_password(self, service: str, username: str, password: str) -> None:
        raise RuntimeError(f"locked {ACCESS_TOKEN}")


def test_keyring_error_is_keyring_unavailable_without_detail(
    config: Config, use_keyring: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        store,
        "ALLOWED_BACKENDS",
        store.ALLOWED_BACKENDS | {f"{BrokenKeyring.__module__}.{BrokenKeyring.__qualname__}"},
    )
    use_keyring(BrokenKeyring())
    with pytest.raises(AuthError) as exc:
        status(config)
    assert exc.value.code == "keyring_unavailable"
    assert str(exc.value) == "OS keyring is locked or unreachable; unlock it and retry."
    assert exc.value.__cause__ is None
    _assert_no_secrets(str(exc.value))


def test_save_failure_after_login_is_keyring_unavailable(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, monkeypatch: Any
) -> None:
    def broken(self: MemoryKeyring, service: str, username: str, password: str) -> None:
        raise RuntimeError(f"locked {REFRESH_TOKEN}")

    monkeypatch.setattr(MemoryKeyring, "set_password", broken)
    with pytest.raises(AuthError) as exc:
        login(config, lambda _m: None)
    assert exc.value.code == "keyring_unavailable"
    assert mem_keyring.store == {}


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


def test_login_replaces_previous_account(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, uids=("old-uid",))
    fake_msal.device_uid = "new-uid"
    login(config, lambda _m: None)
    assert fake_msal.built[0]["accounts_at_build"] == 0  # started from an empty cache
    cache = msal.SerializableTokenCache()
    cache.deserialize(mem_keyring.store[(SERVICE, CLIENT_ID)])
    homes = {a["home_account_id"] for a in cache.search(msal.TokenCache.CredentialType.ACCOUNT)}
    assert len(homes) == 1 and next(iter(homes)).startswith("new-uid.")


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


def test_multiple_accounts_is_auth_required(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, uids=("uid-1", "uid-2"))
    for call in (lambda: asyncio.run(get_access_token(config)), lambda: status(config)):
        with pytest.raises(AuthError) as exc:
            call()
        assert exc.value.code == "auth_required"
    assert fake_msal.silent_calls == 0


@pytest.mark.parametrize("error", ["invalid_grant", "interaction_required", "consent_required"])
def test_reauth_errors_map_to_auth_required(
    error: str, config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "error"
    fake_msal.silent_error = error
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"
    _assert_no_secrets(str(exc.value), repr(exc.value))


@pytest.mark.parametrize("error", ["temporarily_unavailable", "invalid_client", "server_error"])
def test_other_errors_map_to_auth_failed(
    error: str, config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "error"
    fake_msal.silent_error = error
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_failed"
    _assert_no_secrets(str(exc.value), repr(exc.value))


def test_silent_none_maps_to_auth_required(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "none"
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"


def test_silent_non_dict_maps_to_auth_failed(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring)
    fake_msal.silent_mode = "odd"
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_failed"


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


def test_granted_scopes_survive_expired_access_token(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    # MSAL's search hides expired access tokens; consent is still recorded (#48).
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read openid", expires_in=-60)
    assert granted_scopes(config) == frozenset({"Mail.ReadWrite", "Calendars.Read", "openid"})
    assert status(config).granted_scopes == granted_scopes(config)


def test_granted_scopes_newest_entry_of_selected_account_only(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    cache = msal.SerializableTokenCache()
    now = int(time.time())
    old = token_response(scope="Mail.Read Calendars.ReadWrite", expires_in=7200)
    new = token_response(scope="Mail.Read", expires_in=3600)
    for when, response in ((now - 100, old), (now, new)):
        cache.add(
            {
                "client_id": CLIENT_ID,
                "scope": response["scope"].split(),
                "token_endpoint": "https://login.microsoftonline.com/"
                "9188040d-6c67-4c5b-b112-36a304b66dad/oauth2/v2.0/token",
                "response": response,
            },
            now=when,
        )
    # An AccessToken of another (orphaned) account must be ignored.
    other = msal.SerializableTokenCache()
    seed_cache(other, uid="uid-2", scope="Contacts.Read")
    for key, value in other._cache.get("AccessToken", {}).items():
        cache._cache.setdefault("AccessToken", {})[key] = value
    mem_keyring.store[(SERVICE, CLIENT_ID)] = cache.serialize()
    assert granted_scopes(config) == frozenset({"Mail.Read"})
    st = status(config)
    assert st.granted_scopes == frozenset({"Mail.Read"})
    assert st.expires_at is not None
    assert abs(st.expires_at.timestamp() - (now + 3600)) < 5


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
    # the flag may be set only in the MCP client config: say to set it in this shell too
    assert "). If a capability flag (HOOT_ALLOW_MAIL_MARK" in st.warnings[0]
    assert "this shell too" in st.warnings[0]


def test_corrupt_cache_is_auth_required(config: Config, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, CLIENT_ID)] = "not json"
    with pytest.raises(AuthError) as exc:
        status(config)
    assert exc.value.code == "auth_required"


def test_auth_error_unknown_code_falls_back() -> None:
    assert AuthError("whatever").code == "auth_failed"
    assert MESSAGES["keyring_unavailable"].startswith("OS keyring is locked or unreachable")


# --- real msal.PublicClientApplication with a stub http_client (no network) ---------


@pytest.fixture
def real_msal(monkeypatch: pytest.MonkeyPatch) -> Iterator[StubHttp]:
    stub = StubHttp()
    real = msal.PublicClientApplication
    monkeypatch.setattr(msal, "PublicClientApplication", functools.partial(real, http_client=stub))
    yield stub
    assert stub.unhandled == []


def test_real_msal_rejects_reserved_scopes(real_msal: StubHttp) -> None:
    app = core._build_app(CLIENT_ID, msal.SerializableTokenCache())
    with pytest.raises(ValueError, match="reserved"):
        app.initiate_device_flow(scopes=["Mail.Read", "offline_access"])


def test_real_msal_login_silent_and_status(
    config: Config, real_msal: StubHttp, mem_keyring: MemoryKeyring
) -> None:
    real_msal.token_responses.append(token_response())
    prompts: list[str] = []
    assert login(config, prompts.append) == USERNAME
    assert USER_CODE in prompts[0]
    assert set(real_msal.device_scope.split()) == {
        "Mail.Read",
        "Calendars.Read",
        "offline_access",
        "openid",
        "profile",
    }
    assert real_msal.grants == ["urn:ietf:params:oauth:grant-type:device_code"]

    # Silent from the real cache format: fresh AT served without a token request.
    assert asyncio.run(get_access_token(config)) == ACCESS_TOKEN
    assert real_msal.grants == ["urn:ietf:params:oauth:grant-type:device_code"]

    st = status(config)
    assert st.username == USERNAME
    assert st.granted_scopes == frozenset(
        {"Mail.Read", "Calendars.Read", "openid", "profile", "offline_access"}
    )
    assert st.expires_at is not None
    assert granted_scopes(config) == st.granted_scopes
    assert all(not url.startswith("http://") for _, url in real_msal.requests)


def test_real_msal_refresh_writes_back(
    config: Config, real_msal: StubHttp, mem_keyring: MemoryKeyring
) -> None:
    real_msal.token_responses += [
        token_response(expires_in=60),
        token_response(access_token=ACCESS_TOKEN, expires_in=3600),
    ]
    login(config, lambda _m: None)
    writes = mem_keyring.writes
    assert asyncio.run(get_access_token(config)) == ACCESS_TOKEN
    assert real_msal.grants[-1] == "refresh_token"
    assert mem_keyring.writes == writes + 1


def test_real_msal_multiple_accounts_is_auth_required(
    config: Config, real_msal: StubHttp, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, uids=("uid-1", "uid-2"))
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"
    assert real_msal.grants == []


def test_real_msal_invalid_grant_is_auth_required(
    config: Config, real_msal: StubHttp, mem_keyring: MemoryKeyring, monkeypatch: Any
) -> None:
    signed_in(mem_keyring, expires_in=60)
    real_msal.token_responses.append({"error": "invalid_grant", "error_description": "x"})
    original = real_msal.post

    def post(url: str, **kw: Any) -> Any:
        resp = original(url, **kw)
        if resp.text and '"invalid_grant"' in resp.text:
            resp.status_code = 400
        return resp

    monkeypatch.setattr(real_msal, "post", post)
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"
