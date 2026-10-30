"""HOOT_ALLOW_MAIL_MARK: login/silent/status scopes (ADR-20261029-mail-mark)."""

from __future__ import annotations

import asyncio
from dataclasses import replace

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


def test_status_readwrite_without_flag_is_excess(
    config: Config, mem_keyring: MemoryKeyring
) -> None:
    signed_in(mem_keyring, scope="Mail.ReadWrite Calendars.Read offline_access")
    st = status(config)
    assert len(st.warnings) == 1
    assert "Mail.ReadWrite" in st.warnings[0]
