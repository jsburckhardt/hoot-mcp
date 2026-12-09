"""Google token refresh, granted scopes and status (CC-google-auth)."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

import hoot.auth as auth
import hoot.google.oauth as oauth
from hoot.auth.errors import AuthError
from hoot.config import GMAIL_MODIFY, GMAIL_READONLY

from .fakes import (
    ACCESS,
    EMAIL,
    G_SECRET,
    KEY,
    MODIFY_SCOPE,
    NEW_ACCESS,
    NEW_REFRESH,
    READ_SCOPE,
    REFRESH,
    SECRETS,
    FakeGoogle,
    MemoryKeyring,
    entry,
    gconfig,
)

SERVICE = "hoot-mcp"


def token(config: object = None) -> str:
    return asyncio.run(auth.get_access_token(config or gconfig()))  # type: ignore[arg-type]


def stored(mem: MemoryKeyring, name: str = KEY) -> dict[str, object]:
    data = json.loads(mem.store[(SERVICE, name)])
    assert isinstance(data, dict)
    return data


def test_cached_token_used_without_network(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=3600)
    assert token() == ACCESS
    assert google.requests == []


def test_expiring_token_is_refreshed_and_written_back(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=30)  # within the 60 s margin
    assert token() == NEW_ACCESS
    (form,) = google.forms(oauth.TOKEN_URL)
    assert form == {
        "grant_type": "refresh_token",
        "refresh_token": REFRESH,
        "client_id": gconfig().google_client_id,
        "client_secret": G_SECRET,
    }
    data = stored(mem_keyring)
    assert data["access_token"] == NEW_ACCESS
    assert data["refresh_token"] == REFRESH  # not rotated: kept
    assert data["email"] == EMAIL
    assert int(str(data["expires_at"])) > time.time() + 3000


def test_rotated_refresh_token_replaces_old(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=-10)
    google.refresh_body["refresh_token"] = NEW_REFRESH
    google.refresh_body["scope"] = MODIFY_SCOPE
    assert token() == NEW_ACCESS
    data = stored(mem_keyring)
    assert data["refresh_token"] == NEW_REFRESH
    assert data["scope"] == MODIFY_SCOPE  # granted scopes follow each token response


def test_missing_scope_in_refresh_keeps_stored(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    del google.refresh_body["scope"]
    token()
    assert stored(mem_keyring)["scope"] == READ_SCOPE


def test_invalid_grant_is_auth_required_with_7_day_hint(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    original = entry(expires_in=0)
    mem_keyring.store[(SERVICE, f"{KEY}:gmail")] = original
    google.refresh_status = 400
    google.refresh_body = {"error": "invalid_grant", "error_description": "Token has been expired"}
    with pytest.raises(AuthError) as exc:
        token(gconfig(account="gmail"))
    err = exc.value
    assert err.code == "auth_required"
    msg = str(err)
    assert "7 days" in msg and "Google" in msg
    assert "hoot login --account gmail --provider google" in msg
    assert "[account gmail]" in msg
    assert "Token has been expired" not in msg
    assert mem_keyring.store[(SERVICE, f"{KEY}:gmail")] == original  # untouched


@pytest.mark.parametrize(("status", "body"), [(500, {}), (401, {"error": "invalid_client"})])
def test_other_refresh_errors_are_auth_failed(
    google: FakeGoogle, mem_keyring: MemoryKeyring, status: int, body: dict[str, str]
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    google.refresh_status = status
    google.refresh_body = body
    with pytest.raises(AuthError) as exc:
        token()
    assert exc.value.code == "auth_failed"


def test_refresh_network_error(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    google.fail_network = True
    with pytest.raises(AuthError) as exc:
        token()
    assert exc.value.code == "auth_failed"
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


def test_malformed_refresh_response(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    google.refresh_body = {"access_token": NEW_ACCESS, "expires_in": "soon"}
    with pytest.raises(AuthError) as exc:
        token()
    assert exc.value.code == "auth_failed"


def test_logout_during_refresh_does_not_resurrect(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    google.on_refresh = lambda: mem_keyring.store.pop((SERVICE, KEY))
    with pytest.raises(AuthError) as exc:
        token()
    assert exc.value.code == "auth_required"
    assert mem_keyring.store == {}


def test_newer_entry_written_during_refresh_is_kept(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    # Another process (re-login or a second server) stored a newer entry meanwhile.
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    newer = entry(access="ya29.other", refresh="1//other", expires_in=7200)
    google.on_refresh = lambda: mem_keyring.store.__setitem__((SERVICE, KEY), newer)
    assert token() == NEW_ACCESS
    assert mem_keyring.store[(SERVICE, KEY)] == newer


def test_unchanged_entry_is_written_back_after_refresh(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)
    assert token() == NEW_ACCESS
    assert stored(mem_keyring)["access_token"] == NEW_ACCESS


def test_concurrent_calls_refresh_once(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(expires_in=0)

    async def main() -> list[str]:
        cfg = gconfig()
        return list(await asyncio.gather(*(auth.get_access_token(cfg) for _ in range(5))))

    assert asyncio.run(main()) == [NEW_ACCESS] * 5
    assert len(google.forms(oauth.TOKEN_URL)) == 1


@pytest.mark.parametrize(
    "raw",
    [
        "{not json",
        "[]",
        json.dumps({"v": 2}),
        json.dumps(
            {"v": 1, "refresh_token": "", "access_token": "a", "expires_at": 1, "scope": ""}
        ),
        json.dumps(
            {"v": 1, "refresh_token": "r", "access_token": "a", "expires_at": "1", "scope": ""}
        ),
        json.dumps(
            {"v": 1, "refresh_token": "r", "access_token": "a", "expires_at": True, "scope": ""}
        ),
    ],
)
def test_corrupt_entry_is_auth_required(
    google: FakeGoogle, mem_keyring: MemoryKeyring, raw: str
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = raw
    with pytest.raises(AuthError) as exc:
        token()
    assert exc.value.code == "auth_required"
    assert google.requests == []


def test_not_signed_in(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    with pytest.raises(AuthError) as exc:
        token(gconfig(account="gmail"))
    assert exc.value.code == "auth_required"
    assert "--provider google" in str(exc.value)


def test_never_reads_microsoft_or_other_account(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()  # unnamed google entry
    mem_keyring.store[(SERVICE, "00000000-0000-0000-0000-000000000001:gmail")] = entry()
    with pytest.raises(AuthError):
        token(gconfig(account="gmail"))


def test_granted_scopes_from_stored_scope(mem_keyring: MemoryKeyring) -> None:
    assert auth.granted_scopes(gconfig()) == frozenset()
    mem_keyring.store[(SERVICE, KEY)] = entry(scope=MODIFY_SCOPE)
    assert auth.granted_scopes(gconfig()) == set(MODIFY_SCOPE.split())
    assert auth.mail_mark_granted(auth.granted_scopes(gconfig()), "google")
    assert not auth.mail_mark_granted(frozenset({"Mail.ReadWrite"}), "google")
    assert auth.mail_mark_granted(frozenset({"mail.readwrite"}))
    assert not auth.mail_mark_granted(frozenset({GMAIL_MODIFY}), "microsoft")
    from hoot.google import oauth as goauth

    assert goauth.gmail_modify_granted(frozenset({GMAIL_MODIFY}))
    assert not goauth.gmail_modify_granted(frozenset({"Mail.ReadWrite"}))
    assert goauth.mail_mark_granted is not goauth.gmail_modify_granted  # compat alias kept


def test_status_signed_in(mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()
    st = auth.status(gconfig())
    assert st.username == EMAIL
    assert st.granted_scopes == set(READ_SCOPE.split())
    assert st.expires_at is not None
    assert st.warnings == ()
    for secret in SECRETS:
        assert secret not in repr(st)


def test_status_not_signed_in(mem_keyring: MemoryKeyring) -> None:
    st = auth.status(gconfig())
    assert st.username is None and st.granted_scopes == frozenset()


def test_status_mark_flag_without_modify_warns(mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, f"{KEY}:gmail")] = entry()
    (warning,) = auth.status(gconfig(allow_mail_mark=True, account="gmail")).warnings
    assert "gmail.modify is not granted" in warning
    assert "hoot login --provider google --account gmail" in warning


def test_status_modify_granted_loud_warning(mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(scope=MODIFY_SCOPE)
    warnings = auth.status(gconfig(allow_mail_mark=True)).warnings
    assert len(warnings) == 1 and "SENDING" in warnings[0]


def test_status_over_scope_warns(mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry(scope=MODIFY_SCOPE)  # flag off
    warnings = auth.status(gconfig()).warnings
    assert any("exceed enabled capabilities" in w and GMAIL_MODIFY in w for w in warnings)
    assert any("myaccount.google.com/permissions" in w for w in warnings)
    # the flag may be set only in the MCP client config: say to set it in this shell too
    assert any("HOOT_ALLOW_MAIL_MARK" in w and "this shell too" in w for w in warnings)


def test_status_calendar_write_inert(mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()
    (warning,) = auth.status(gconfig(allow_calendar_write=True)).warnings
    assert "no effect" in warning


def test_status_mail_move_on_google(mem_keyring: MemoryKeyring) -> None:
    # ADR-20261107-mail-move Amendments (#60): Gmail move uses gmail.modify.
    mem_keyring.store[(SERVICE, KEY)] = entry()  # read-only grant
    move = gconfig(allow_mail_move=True, mail_move_folders=("ole",))
    (warning,) = auth.status(move).warnings
    assert "HOOT_ALLOW_MAIL_MOVE" in warning and "move_messages" in warning
    assert "gmail.modify is not granted" in warning and "hoot login --provider google" in warning
    # Flag without folders: unavailable, read-only scopes requested.
    (empty,) = auth.status(gconfig(allow_mail_move=True)).warnings
    assert "HOOT_MAIL_MOVE_FOLDERS is empty" in empty
    assert auth.request_scopes(gconfig(allow_mail_move=True)) == auth.request_scopes(gconfig())
    # Move-only, mark-only and both request exactly gmail.modify (never gmail.readonly too).
    mark = gconfig(allow_mail_mark=True)
    both = gconfig(allow_mail_mark=True, allow_mail_move=True, mail_move_folders=("ole",))
    for cfg in (move, mark, both):
        assert GMAIL_MODIFY in auth.request_scopes(cfg)
        assert GMAIL_READONLY not in auth.request_scopes(cfg)
    assert auth.request_scopes(move) == auth.request_scopes(mark) == auth.request_scopes(both)
    # Granted gmail.modify with move only: not over-scoped, the send warning shows.
    mem_keyring.store[(SERVICE, KEY)] = entry(scope=MODIFY_SCOPE)
    warnings = auth.status(move).warnings
    assert not any("exceed" in w for w in warnings)
    assert any("SENDING" in w and "move_messages" in w for w in warnings)
