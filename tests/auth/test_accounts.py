"""Named accounts (#38, ADR-20261028-multi-account): isolation, index, --expect, legacy."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import msal  # type: ignore[import-untyped]
import pytest

import hoot.auth.store as store
from auth.fakes import (
    ACCESS_TOKEN,
    CLIENT_ID,
    REFRESH_TOKEN,
    USERNAME,
    FakeMSAL,
    MemoryKeyring,
    seed_cache,
)
from hoot.auth import AuthError, get_access_token, known_accounts, login, logout, status
from hoot.cli import main
from hoot.config import Config, ConfigError, load_config, validate_account

SERVICE = "hoot-mcp"
INDEX = (SERVICE, f"{CLIENT_ID}/index")
LEGACY = (SERVICE, CLIENT_ID)
PERSONAL_ADDR = "personal@example.com"
WORK_ADDR = "work@example.com"
REFRESHED = "SECRET-AT-uid-w-refreshed"

BAD_NAMES = [
    "",
    "-work",
    "Work",
    "work:index",
    "a:b",
    "../x",
    "a/b",
    "index/..",
    "a b",
    "a.b",
    "a_b",
    "work\n",
    "\nwork",
    "wörk",
    "a" * 41,
]


def key(account: str) -> tuple[str, str]:
    return (SERVICE, f"{CLIENT_ID}:{account}")


def access_token_of(uid: str) -> str:
    return f"SECRET-AT-{uid}"


def seed_account(
    backend: MemoryKeyring, account: str | None, username: str, uid: str, **kwargs: Any
) -> None:
    cache = msal.SerializableTokenCache()
    seed_cache(cache, uid=uid, username=username, access_token=access_token_of(uid), **kwargs)
    backend.store[LEGACY if account is None else key(account)] = cache.serialize()
    if account is not None:
        names = set(json.loads(backend.store.get(INDEX, "[]"))) | {account}
        backend.store[INDEX] = json.dumps(sorted(names))


def with_account(config: Config, account: str | None) -> Config:
    return Config(
        client_id=config.client_id, keyring_timeout=config.keyring_timeout, account=account
    )


def record_reads(monkeypatch: pytest.MonkeyPatch, backend: MemoryKeyring) -> list[str]:
    seen: list[str] = []
    original_get, original_set = backend.get_password, backend.set_password

    def get(service: str, username: str) -> str | None:
        seen.append(username)
        return original_get(service, username)

    def set_(service: str, username: str, password: str) -> None:
        seen.append(f"set:{username}")
        original_set(service, username, password)

    monkeypatch.setattr(backend, "get_password", get)
    monkeypatch.setattr(backend, "set_password", set_)
    return seen


# --- name validation ------------------------------------------------------------------


@pytest.mark.parametrize("name", BAD_NAMES)
def test_bad_account_names_rejected_everywhere(name: str) -> None:
    with pytest.raises(ConfigError) as exc:
        validate_account(name)
    assert name.strip() == "" or name not in str(exc.value)
    with pytest.raises(ValueError):
        store.entry_name(CLIENT_ID, name)
    if name.strip() == name and name:  # HOOT_ACCOUNT strips whitespace like every var
        with pytest.raises(ConfigError) as exc2:
            load_config({"HOOT_ACCOUNT": name})
        assert "HOOT_ACCOUNT" in str(exc2.value)


@pytest.mark.parametrize("name", ["a", "personal", "work", "index", "a-1", "0", "a" * 40])
def test_good_account_names(name: str) -> None:
    assert validate_account(name) == name
    entry = store.entry_name(CLIENT_ID, name)
    assert entry == f"{CLIENT_ID}:{name}"
    assert entry not in (CLIENT_ID, store.index_name(CLIENT_ID))


def test_no_account_is_legacy_entry() -> None:
    assert store.entry_name(CLIENT_ID, None) == CLIENT_ID


# --- login / logout / index -------------------------------------------------------------


def test_named_login_stores_own_entry_and_index(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    assert login(with_account(config, "personal"), lambda _m: None) == USERNAME
    assert key("personal") in mem_keyring.store
    assert LEGACY not in mem_keyring.store
    assert json.loads(mem_keyring.store[INDEX]) == ["personal"]
    login(with_account(config, "work"), lambda _m: None)
    assert json.loads(mem_keyring.store[INDEX]) == ["personal", "work"]
    assert known_accounts(config) == ["personal", "work"]
    # the index holds names only
    assert ACCESS_TOKEN not in mem_keyring.store[INDEX]
    assert REFRESH_TOKEN not in mem_keyring.store[INDEX]


def test_legacy_login_does_not_touch_index(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    work_before = mem_keyring.store[key("work")]
    login(config, lambda _m: None)
    assert LEGACY in mem_keyring.store
    assert json.loads(mem_keyring.store[INDEX]) == ["work"]
    assert mem_keyring.store[key("work")] == work_before


def test_relogin_replaces_only_that_account(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    seed_account(mem_keyring, None, PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    legacy_before = mem_keyring.store[LEGACY]
    login(with_account(config, "work"), lambda _m: None)
    assert mem_keyring.store[LEGACY] == legacy_before
    assert status(with_account(config, "work")).username == USERNAME
    assert status(config).username == PERSONAL_ADDR


def test_logout_removes_only_that_account_and_index_row(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    seed_account(mem_keyring, None, PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    assert logout(with_account(config, "work")) is True
    assert key("work") not in mem_keyring.store
    assert key("personal") in mem_keyring.store and LEGACY in mem_keyring.store
    assert json.loads(mem_keyring.store[INDEX]) == ["personal"]
    assert logout(with_account(config, "work")) is False
    assert logout(with_account(config, "personal")) is True
    assert INDEX not in mem_keyring.store  # empty index removed
    assert LEGACY in mem_keyring.store
    assert logout(config) is True
    assert mem_keyring.store == {}


def test_logout_cleans_stale_index_row(config: Config, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[INDEX] = json.dumps(["gone", "work"])
    assert logout(with_account(config, "gone")) is False
    assert json.loads(mem_keyring.store[INDEX]) == ["work"]


def test_login_repairs_corrupt_or_missing_index(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    mem_keyring.store[INDEX] = "not json"
    login(with_account(config, "work"), lambda _m: None)
    assert mem_keyring.store[INDEX] == json.dumps(["work"])  # personal is re-added on its login
    del mem_keyring.store[INDEX]
    login(with_account(config, "personal"), lambda _m: None)
    assert json.loads(mem_keyring.store[INDEX]) == ["personal"]


def test_login_re_merges_index_overwritten_by_concurrent_login(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    original_set = mem_keyring.set_password
    raced: list[bool] = []

    def racing_set(service: str, username: str, password: str) -> None:
        original_set(service, username, password)
        if username == store.index_name(CLIENT_ID) and not raced:
            raced.append(True)  # another `hoot login` writes its stale view
            original_set(service, username, json.dumps(["other", "personal"]))

    monkeypatch.setattr(mem_keyring, "set_password", racing_set)
    login(with_account(config, "work"), lambda _m: None)
    assert json.loads(mem_keyring.store[INDEX]) == ["other", "personal", "work"]


def test_corrupt_index_is_ignored_and_never_trusted(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    for raw in ("not json", "{}", '"work"', "[1, null]"):
        mem_keyring.store[INDEX] = raw
        assert known_accounts(config) == []
    mem_keyring.store[INDEX] = json.dumps(["work", "../x", "a:b", "Work", "work"])
    assert known_accounts(config) == ["work"]


# --- --expect ------------------------------------------------------------------------------


@pytest.mark.parametrize("claims", [{"preferred_username": "other@example.com"}, {}, None])
def test_expect_mismatch_stores_nothing(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, claims: Any
) -> None:
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    before = dict(mem_keyring.store)
    writes = mem_keyring.writes
    fake_msal.device_result = {
        "access_token": ACCESS_TOKEN,
        "refresh_token": REFRESH_TOKEN,
        "id_token_claims": claims,
    }
    with pytest.raises(AuthError) as exc:
        login(with_account(config, "work"), lambda _m: None, expect=WORK_ADDR)
    assert exc.value.code == "account_mismatch"
    assert mem_keyring.store == before
    assert mem_keyring.writes == writes
    assert json.loads(mem_keyring.store[INDEX]) == ["personal"]
    assert ACCESS_TOKEN not in str(exc.value)


def test_expect_match_is_case_insensitive(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    login(with_account(config, "work"), lambda _m: None, expect=f" {USERNAME.upper()} ")
    assert key("work") in mem_keyring.store
    assert known_accounts(config) == ["work"]


# --- serve bound to one account -----------------------------------------------------


def test_bound_account_missing_is_auth_required_naming_it(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_account(mem_keyring, None, PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    seen = record_reads(monkeypatch, mem_keyring)
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(with_account(config, "work")))
    assert exc.value.code == "auth_required"
    assert "hoot login --account work" in str(exc.value)
    assert seen == [f"{CLIENT_ID}:work"]  # no fallback to legacy or other accounts


def cached_accounts(raw: str) -> list[dict[str, Any]]:
    cache = msal.SerializableTokenCache()
    cache.deserialize(raw)
    return list(cache.search(msal.TokenCache.CredentialType.ACCOUNT))


def test_bound_account_returns_its_own_cached_token(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    seed_account(mem_keyring, None, "legacy@example.com", "uid-l")
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    tokens = {
        name: asyncio.run(get_access_token(with_account(config, name)))
        for name in (None, "personal", "work")
    }
    assert tokens == {
        None: access_token_of("uid-l"),
        "personal": access_token_of("uid-p"),
        "work": access_token_of("uid-w"),
    }
    assert fake_msal.refreshes == 0


def test_bound_account_reads_and_writes_only_its_entry(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_account(mem_keyring, None, "legacy@example.com", "uid-l")
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w", expires_in=60)  # -> refresh
    others = {k: v for k, v in mem_keyring.store.items() if k != key("work")}
    fake_msal.silent_mode = "refresh"  # forces a cache write-back
    fake_msal.refresh_token_value = REFRESHED
    seen = record_reads(monkeypatch, mem_keyring)
    token = asyncio.run(get_access_token(with_account(config, "work")))
    assert token == REFRESHED
    assert fake_msal.refreshes == 1
    assert set(seen) <= {f"{CLIENT_ID}:work", f"set:{CLIENT_ID}:work"}
    assert f"set:{CLIENT_ID}:work" in seen
    assert {k: v for k, v in mem_keyring.store.items() if k != key("work")} == others
    accounts = cached_accounts(mem_keyring.store[key("work")])
    assert len(accounts) == 1  # the refresh kept the one account, did not add another
    assert accounts[0]["home_account_id"].startswith("uid-w.")
    assert accounts[0]["username"] == WORK_ADDR
    assert status(with_account(config, "work")).username == WORK_ADDR


def test_refresh_after_logout_does_not_resurrect_entry(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    fake_msal.silent_mode = "refresh"
    # `hoot logout --account work` lands while the server is refreshing
    fake_msal.before_refresh = lambda: logout(with_account(config, "work"))
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(with_account(config, "work")))
    assert exc.value.code == "auth_required"
    assert "hoot login --account work" in str(exc.value)
    assert key("work") not in mem_keyring.store
    assert json.loads(mem_keyring.store[INDEX]) == ["personal"]


def test_refresh_write_back_requires_existing_entry(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    with pytest.raises(AuthError) as exc:
        store.save(CLIENT_ID, "work", "{}", 0.5, update_index=False)
    assert exc.value.code == "auth_required"
    assert mem_keyring.store == {}
    with pytest.raises(AuthError):
        store.save(CLIENT_ID, None, "{}", 0.5, update_index=False)
    assert mem_keyring.store == {}


def test_legacy_server_never_reads_named_entries(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    seen = record_reads(monkeypatch, mem_keyring)
    with pytest.raises(AuthError) as exc:
        asyncio.run(get_access_token(config))
    assert exc.value.code == "auth_required"
    assert "--account" not in str(exc.value)
    assert seen == [CLIENT_ID]


# --- CLI end to end with the in-memory keyring ---------------------------------------


@pytest.fixture
def cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOOT_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("HOOT_KEYRING_TIMEOUT", "0.5")
    monkeypatch.delenv("HOOT_ACCOUNT", raising=False)


def test_status_lists_accounts_without_secrets(
    cli_env: None, mem_keyring: MemoryKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_account(mem_keyring, None, "legacy@example.com", "uid-l")
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    del mem_keyring.store[key("work")]  # indexed but signed out
    assert main(["status"]) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == [
        "Accounts:",
        "  (default): legacy@example.com",
        f"  personal: {PERSONAL_ADDR}",
        "  work: not signed in",
        "Details: hoot status --account NAME",
    ]
    for secret in (ACCESS_TOKEN, REFRESH_TOKEN, "secret", "Mail.Read"):
        assert secret not in out + err


def test_status_with_account_shows_details(
    cli_env: None, mem_keyring: MemoryKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    assert main(["status", "--account", "work"]) == 0
    out = capsys.readouterr().out
    assert "Account name: work" in out and f"Account: {WORK_ADDR}" in out
    assert "Granted scopes:" in out and ACCESS_TOKEN not in out
    assert main(["status", "--account", "personal"]) == 0
    assert "hoot login --account personal" in capsys.readouterr().out


def test_cli_login_expect_mismatch_exit_1_stores_nothing(
    cli_env: None,
    fake_msal: FakeMSAL,
    mem_keyring: MemoryKeyring,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["login", "--account", "work", "--expect", WORK_ADDR]) == 1
    err = capsys.readouterr().err
    assert "nothing was stored" in err and ACCESS_TOKEN not in err
    assert mem_keyring.store == {}
    assert main(["login", "--account", "work", "--expect", USERNAME]) == 0
    assert set(mem_keyring.store) == {key("work"), INDEX}


def test_cli_logout_account(
    cli_env: None, mem_keyring: MemoryKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    seed_account(mem_keyring, "personal", PERSONAL_ADDR, "uid-p")
    assert main(["logout", "--account", "work"]) == 0
    assert "Signed out (account work): local token cache removed." in capsys.readouterr().out
    assert set(mem_keyring.store) == {key("personal"), INDEX}
    assert json.loads(mem_keyring.store[INDEX]) == ["personal"]


def test_status_notes_unreadable_index(
    cli_env: None, mem_keyring: MemoryKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_account(mem_keyring, None, "legacy@example.com", "uid-l")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    mem_keyring.store[INDEX] = "{corrupt"
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "account index is unreadable" in out and "hoot login --account NAME" in out
    assert "Account: legacy@example.com" in out
    del mem_keyring.store[INDEX]  # no index at all: plain v0.1 output
    assert main(["status"]) == 0
    assert "unreadable" not in capsys.readouterr().out


def test_cli_logout_names_default_when_named_accounts_exist(
    cli_env: None, mem_keyring: MemoryKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    seed_account(mem_keyring, None, "legacy@example.com", "uid-l")
    seed_account(mem_keyring, "work", WORK_ADDR, "uid-w")
    assert main(["logout"]) == 0
    assert "Signed out (account (default)): local token cache removed." in capsys.readouterr().out
    assert main(["logout"]) == 0
    assert "Not signed in (account (default))." in capsys.readouterr().out
    assert main(["logout", "--account", "work"]) == 0
    assert "Signed out (account work)" in capsys.readouterr().out
    assert main(["logout"]) == 0  # no named accounts left: v0.1 wording
    assert capsys.readouterr().out.startswith("Not signed in.")


@pytest.mark.parametrize("command", [["status"], ["logout"], ["login"]])
def test_malformed_hoot_account_does_not_break_account_commands(
    cli_env: None,
    fake_msal: FakeMSAL,
    mem_keyring: MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    monkeypatch.setenv("HOOT_ACCOUNT", "../SECRET")
    assert main(command) == 0
    err = capsys.readouterr().err
    assert "configuration error" not in err
    assert "HOOT_ACCOUNT=(invalid name) is ignored" in err and "SECRET" not in err
    assert main(["serve"]) == 1  # serve still validates it
    assert "configuration error" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["status", "logout", "login"])
def test_warns_when_hoot_account_differs_from_flag(
    cli_env: None,
    fake_msal: FakeMSAL,
    mem_keyring: MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    monkeypatch.setenv("HOOT_ACCOUNT", "work")
    assert main([command]) == 0
    err = capsys.readouterr().err
    assert f"HOOT_ACCOUNT=work is ignored by `hoot {command}`" in err
    assert "using the (default) account" in err
    assert main([command, "--account", "personal"]) == 0
    assert "using --account personal" in capsys.readouterr().err
    assert main([command, "--account", "work"]) == 0
    assert "warning" not in capsys.readouterr().err
