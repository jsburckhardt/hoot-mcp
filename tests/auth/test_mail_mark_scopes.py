"""HOOT_ALLOW_MAIL_MARK / HOOT_ALLOW_MAIL_MOVE: login/silent/status scopes.

ADR-20261029-mail-mark, ADR-20261107-mail-move (both use Mail.ReadWrite).
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

from auth.fakes import ACCESS_TOKEN, FakeMSAL, MemoryKeyring, signed_in
from hoot.auth import get_access_token, login, request_scopes, status
from hoot.config import Config


def test_read_only_login_scopes_unchanged(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    login(config, lambda _m: None)
    assert fake_msal.flow_scopes == ["Calendars.Read", "Mail.Read"]


def test_mark_flag_login_requests_readwrite_instead_of_read(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    cfg = replace(config, allow_mail_mark=True)
    assert request_scopes(cfg) == ["Calendars.Read", "Mail.ReadWrite"]
    login(cfg, lambda _m: None)
    assert fake_msal.flow_scopes == ["Calendars.Read", "Mail.ReadWrite"]


def test_silent_with_flag_but_read_only_grant_keeps_read_scopes(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.Read Calendars.Read offline_access")
    cfg = replace(config, allow_mail_mark=True)
    assert asyncio.run(get_access_token(cfg)) == ACCESS_TOKEN
    assert fake_msal.silent_scopes == ["Calendars.Read", "Mail.Read"]


def test_silent_with_flag_and_grant_uses_readwrite(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read offline_access")
    cfg = replace(config, allow_mail_mark=True)
    assert asyncio.run(get_access_token(cfg)) == ACCESS_TOKEN
    assert fake_msal.silent_scopes == ["Calendars.Read", "Mail.ReadWrite"]


def test_status_flag_without_grant_warns_with_relogin_command(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.Read Calendars.Read offline_access")
    st = status(replace(config, allow_mail_mark=True))
    assert len(st.warnings) == 1
    assert "HOOT_ALLOW_MAIL_MARK" in st.warnings[0]
    assert "`hoot login`" in st.warnings[0]


def test_status_flag_with_grant_no_warning_and_shows_scopes(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read offline_access")
    st = status(replace(config, allow_mail_mark=True))
    assert st.warnings == ()
    assert "Mail.ReadWrite" in st.granted_scopes


# --- HOOT_ALLOW_MAIL_MOVE shares Mail.ReadWrite (ADR-20261107-mail-move) -----------


def _move(config: Config, **kw: Any) -> Config:
    return replace(config, allow_mail_move=True, mail_move_folders=("ole",), **kw)


def test_move_flag_login_requests_readwrite_instead_of_read(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    cfg = _move(config)
    login(cfg, lambda _m: None)
    assert fake_msal.flow_scopes == ["Calendars.Read", "Mail.ReadWrite"]
    both = replace(cfg, allow_mail_mark=True)
    assert request_scopes(both) == ["Calendars.Read", "Mail.ReadWrite"]


def test_move_flag_without_folders_requests_read_only(config: Config) -> None:
    assert request_scopes(replace(config, allow_mail_move=True)) == ["Calendars.Read", "Mail.Read"]


def test_silent_with_move_flag_but_read_only_grant_keeps_read_scopes(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.Read Calendars.Read offline_access")
    for cfg in (_move(config), _move(config, allow_mail_mark=True)):
        assert asyncio.run(get_access_token(cfg)) == ACCESS_TOKEN
        assert fake_msal.silent_scopes == ["Calendars.Read", "Mail.Read"]


def test_silent_with_move_flag_and_grant_uses_readwrite(
    config: Config, fake_msal: FakeMSAL, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read offline_access")
    assert asyncio.run(get_access_token(_move(config))) == ACCESS_TOKEN
    assert fake_msal.silent_scopes == ["Calendars.Read", "Mail.ReadWrite"]


def test_status_move_only_with_grant_is_not_excess(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read offline_access")
    assert status(_move(config)).warnings == ()
    assert status(_move(config, allow_mail_mark=True)).warnings == ()


def test_status_move_flag_without_grant_warns(config: Config, mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring, scope="Mail.Read Calendars.Read offline_access")
    (warning,) = status(_move(config)).warnings
    assert "HOOT_ALLOW_MAIL_MOVE" in warning and "move_messages" in warning
    assert "`hoot login`" in warning
    both = status(_move(config, allow_mail_mark=True)).warnings
    assert len(both) == 2


def test_status_move_flag_without_folders_warns(config: Config, mem_keyring: MemoryKeyring) -> None:
    signed_in(mem_keyring, scope="Mail.Read Calendars.Read offline_access")
    (warning,) = status(replace(config, allow_mail_move=True)).warnings
    assert "HOOT_MAIL_MOVE_FOLDERS" in warning and "empty" in warning


def test_status_readwrite_without_flag_is_excess(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read offline_access")
    st = status(config)
    assert len(st.warnings) == 1
    assert "Mail.ReadWrite" in st.warnings[0]
