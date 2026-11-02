from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

import hoot.auth as auth
from hoot import __version__
from hoot.auth.errors import MESSAGES
from hoot.cli import main
from hoot.config import Config

CLIENT_ID = "00000000-0000-0000-0000-000000000001"
FAKE_TOKEN = "SECRET-ACCESS-TOKEN-cli"  # noqa: S105 - fake


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOOT_CLIENT_ID", CLIENT_ID)
    monkeypatch.delenv("HOOT_ACCOUNT", raising=False)
    monkeypatch.setattr(auth, "known_accounts", lambda config: [])  # v0.1: no named accounts
    monkeypatch.setattr(auth, "index_unreadable", lambda config: False)


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert __version__ != "0+unknown"
    assert capsys.readouterr().out.strip() == f"hoot {__version__}"


def test_unknown_args_return_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["nope"]) == 2
    assert "usage" in capsys.readouterr().err


def test_no_command_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "login" in out and "logout" in out and "status" in out


def test_login_prompts_on_stderr(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_login(config: Config, prompt: Callable[[str], None], expect: str | None = None) -> str:
        assert config.client_id == CLIENT_ID
        assert config.account is None and expect is None
        prompt("To sign in, open https://www.microsoft.com/link and enter the code ABCD")
        return "user@example.com"

    monkeypatch.setattr(auth, "login", fake_login)
    assert main(["login"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "ABCD" in captured.err and "user@example.com" in captured.err


def test_logout(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(auth, "logout", lambda config: True)
    assert main(["logout"]) == 0
    out = capsys.readouterr().out
    assert "Signed out" in out and auth.CONSENT_URL in out


def test_status_output(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    st = auth.AuthStatus(
        username="user@example.com",
        granted_scopes=frozenset({"Mail.Read", "Calendars.Read"}),
        expires_at=datetime(2026, 10, 26, tzinfo=UTC),
        warnings=("something to check",),
    )
    monkeypatch.setattr(auth, "status", lambda config: st)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "Account: user@example.com" in out
    assert "Granted scopes: Calendars.Read Mail.Read" in out
    assert "2026-10-26T00:00:00+00:00" in out
    assert "Warning: something to check" in out


def test_status_not_signed_in(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    st = auth.AuthStatus(None, frozenset(), None, ())
    monkeypatch.setattr(auth, "status", lambda config: st)
    assert main(["status"]) == 0
    assert "Not signed in" in capsys.readouterr().out


def test_auth_error_fixed_message_exit_1(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(config: Config) -> auth.AuthStatus:
        raise auth.AuthError("keyring_insecure")

    monkeypatch.setattr(auth, "status", boom)
    assert main(["status"]) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == f"hoot: {MESSAGES['keyring_insecure']}"
    assert FAKE_TOKEN not in captured.out + captured.err


def test_missing_client_id_is_config_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("HOOT_CLIENT_ID", raising=False)
    assert main(["logout"]) == 1
    assert "HOOT_CLIENT_ID is not set" in capsys.readouterr().err


def test_invalid_client_id_value_not_echoed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOOT_CLIENT_ID", FAKE_TOKEN)
    assert main(["status"]) == 1
    assert FAKE_TOKEN not in capsys.readouterr().err


def test_unexpected_error_is_generic_exit_1(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(config: Config) -> auth.AuthStatus:
        raise RuntimeError(f"internal detail {FAKE_TOKEN}")

    monkeypatch.setattr(auth, "status", boom)
    assert main(["status"]) == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "hoot: unexpected error"
    assert FAKE_TOKEN not in captured.out + captured.err
    assert "internal detail" not in captured.err


def test_serve_runs_stdio_with_granted_scopes(monkeypatch: pytest.MonkeyPatch) -> None:
    import hoot.server
    from hoot import auth
    from hoot.cli import main

    seen: dict[str, object] = {}

    async def fake_run_stdio(config: object, scopes: frozenset[str], deps: object) -> None:
        seen["scopes"] = scopes
        seen["deps"] = deps

    monkeypatch.setattr(auth, "granted_scopes", lambda config: frozenset({"Mail.Read"}))
    monkeypatch.setattr(hoot.server, "run_stdio", fake_run_stdio)
    assert main(["serve"]) == 0
    assert seen["scopes"] == frozenset({"Mail.Read"})
    from hoot.tools.deps import ToolDeps

    assert isinstance(seen["deps"], ToolDeps)


def test_serve_without_login_uses_no_scopes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import hoot.server
    from hoot import auth
    from hoot.cli import main

    seen: dict[str, object] = {}

    async def fake_run_stdio(config: object, scopes: frozenset[str], deps: object) -> None:
        seen["scopes"] = scopes

    def not_signed_in(config: object) -> frozenset[str]:
        raise auth.AuthError("auth_required")

    monkeypatch.setattr(auth, "granted_scopes", not_signed_in)
    monkeypatch.setattr(hoot.server, "run_stdio", fake_run_stdio)
    assert main(["serve"]) == 0
    assert seen["scopes"] == frozenset()
    assert capsys.readouterr().out == ""


def test_serve_signed_out_lists_all_mail_tools_and_closes_client(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Real `hoot serve` path (run_stdio + build_server + make_deps), stdio replaced."""
    from mcp.server.mcpserver import MCPServer

    from hoot.graph import GraphClient

    seen: dict[str, object] = {}
    closed: list[bool] = []

    async def fake_run_stdio_async(self: MCPServer) -> None:
        seen["tools"] = {t.name for t in await self.list_tools()}

    async def fake_aclose(self: GraphClient) -> None:
        closed.append(True)

    def not_signed_in(config: object) -> frozenset[str]:
        raise auth.AuthError("auth_required")

    monkeypatch.setattr(auth, "granted_scopes", not_signed_in)
    monkeypatch.setattr(MCPServer, "run_stdio_async", fake_run_stdio_async)
    monkeypatch.setattr(GraphClient, "aclose", fake_aclose)
    assert main(["serve"]) == 0
    tools = seen["tools"]
    assert isinstance(tools, set)
    assert tools == {
        "list_folders", "list_messages", "get_message", "search_messages",
        "list_events", "get_event", "search_events",
    }  # fmt: skip
    assert closed == [True]
    assert capsys.readouterr().out == ""


# --- named accounts (#38) -------------------------------------------------------------


@pytest.mark.parametrize("bad", ["Work", "a:b", "../x", "a/b", "-x", "a" * 41, "x\n"])
@pytest.mark.parametrize("cmd", ["login", "logout", "status"])
def test_invalid_account_flag_is_usage_error_not_echoed(
    env: None, cmd: str, bad: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([cmd, "--account", bad]) == 2
    err = capsys.readouterr().err
    assert "--account" in err and f"'{bad}'" not in err


def test_login_passes_account_and_expect(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}

    def fake_login(config: Config, prompt: Callable[[str], None], expect: str | None) -> str:
        seen.update(account=config.account, expect=expect)
        return "work@example.com"

    monkeypatch.setenv("HOOT_ACCOUNT", "personal")  # binds serve only; flag decides here
    monkeypatch.setattr(auth, "login", fake_login)
    assert main(["login", "--account", "work", "--expect", "work@example.com"]) == 0
    assert seen == {"account": "work", "expect": "work@example.com"}
    assert "work@example.com (work)" in capsys.readouterr().err
    assert main(["login"]) == 0
    assert seen == {"account": None, "expect": None}


def test_status_lists_when_named_accounts_exist(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(auth, "known_accounts", lambda config: ["personal", "work"])
    monkeypatch.setattr(auth, "has_legacy_entry", lambda config: False)

    def fake_status(config: Config) -> auth.AuthStatus:
        if config.account == "work":
            raise auth.AuthError("auth_required", "work")
        return auth.AuthStatus("personal@example.com", frozenset({"Mail.Read"}), None, ())

    monkeypatch.setattr(auth, "status", fake_status)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "  personal: personal@example.com" in out and "  work: not signed in" in out
    assert "Mail.Read" not in out


def test_serve_bound_to_hoot_account(monkeypatch: pytest.MonkeyPatch) -> None:
    import hoot.server

    seen: list[str | None] = []

    async def fake_run_stdio(config: Config, scopes: frozenset[str], deps: object) -> None:
        seen.append(config.account)

    def granted(config: Config) -> frozenset[str]:
        seen.append(config.account)
        return frozenset()

    monkeypatch.setenv("HOOT_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("HOOT_ACCOUNT", "work")
    monkeypatch.setattr(auth, "granted_scopes", granted)
    monkeypatch.setattr(hoot.server, "run_stdio", fake_run_stdio)
    assert main(["serve"]) == 0
    assert seen == ["work", "work"]
    assert main(["serve", "--account", "personal"]) == 2  # no per-call/flag override


def test_invalid_hoot_account_not_echoed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOOT_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("HOOT_ACCOUNT", "../SECRET")
    assert main(["serve"]) == 1
    err = capsys.readouterr().err
    assert "HOOT_ACCOUNT" in err and "SECRET" not in err


# --- Google provider (#42) -----------------------------------------------------------

G_ID = "123456789012-abcdefghijklmnop0123456789abcdef.apps.googleusercontent.com"
G_SECRET = "GOCSPX-FAKEsecretFAKEsecret0123"  # noqa: S105 - fake


@pytest.fixture
def genv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HOOT_CLIENT_ID", raising=False)
    monkeypatch.delenv("HOOT_ACCOUNT", raising=False)
    monkeypatch.delenv("HOOT_ALLOW_MAIL_MARK", raising=False)
    monkeypatch.setenv("HOOT_PROVIDER", "google")
    monkeypatch.setenv("HOOT_GOOGLE_CLIENT_ID", G_ID)
    monkeypatch.setenv("HOOT_GOOGLE_CLIENT_SECRET", G_SECRET)
    monkeypatch.setattr(auth, "known_accounts", lambda config: [])
    monkeypatch.setattr(auth, "index_unreadable", lambda config: False)


def _fake_google_login(seen: dict[str, object]) -> Callable[..., str]:
    def fake(
        config: Config,
        prompt: Callable[[str], None],
        expect: str | None = None,
        *,
        read_paste: Callable[[], str] | None = None,
        open_browser: bool = False,
    ) -> str:
        seen.update(
            provider=config.provider,
            account=config.account,
            expect=expect,
            open_browser=open_browser,
            paste=read_paste,
        )
        prompt("To sign in to Google, open this URL in a browser:")
        return "user@example.com"

    return fake


def test_login_google_provider_flag_and_browser(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import hoot.cli as cli

    seen: dict[str, object] = {}
    monkeypatch.setattr(auth, "login", _fake_google_login(seen))
    assert (
        main(
            [
                "login",
                "--provider",
                "google",
                "--account",
                "gmail",
                "--browser",
                "--expect",
                "user@example.com",
            ]
        )
        == 0
    )
    assert seen["provider"] == "google" and seen["account"] == "gmail"
    assert seen["open_browser"] is True and seen["expect"] == "user@example.com"
    assert seen["paste"] is cli._read_paste
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "user@example.com" in captured.err
    assert G_SECRET not in captured.err
    assert "WARNING" not in captured.err


def test_login_google_mark_flag_loud_warning(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOOT_ALLOW_MAIL_MARK", "true")
    monkeypatch.setattr(auth, "login", _fake_google_login({}))
    assert main(["login"]) == 0
    err = capsys.readouterr().err
    assert "WARNING" in err and "gmail.modify" in err and "SENDING" in err


def test_read_paste_uses_getpass_on_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    import hoot.cli as cli

    calls: list[tuple[str, object]] = []

    def fake_getpass(prompt: str, stream: object = None) -> str:
        calls.append((prompt, stream))
        return "http://127.0.0.1:1/?state=s&code=c"

    monkeypatch.setattr("getpass.getpass", fake_getpass)
    assert cli._read_paste().startswith("http://127.0.0.1")
    assert calls == [(cli.PASTE_PROMPT, sys.stderr)]


def test_browser_flag_ignored_for_microsoft(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("HOOT_PROVIDER", raising=False)
    monkeypatch.setattr(auth, "login", lambda config, prompt, expect=None: "user@example.com")
    assert main(["login", "--browser"]) == 0
    assert "--browser applies to --provider google only" in capsys.readouterr().err


def test_provider_flag_differs_from_env_warns(
    env: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("HOOT_PROVIDER", raising=False)
    monkeypatch.setenv("HOOT_GOOGLE_CLIENT_ID", G_ID)
    monkeypatch.setenv("HOOT_GOOGLE_CLIENT_SECRET", G_SECRET)
    monkeypatch.setattr(auth, "logout_detail", lambda config: (False, False))
    assert main(["logout", "--provider", "google"]) == 0
    err = capsys.readouterr().err
    assert "HOOT_PROVIDER=microsoft" in err and "hoot serve" in err


def test_invalid_provider_flag_is_usage_error(
    env: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["status", "--provider", "yahoo-secret"]) == 2
    assert "yahoo-secret" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ((True, True), "Google access revoked."),
        (
            (True, False),
            "Could not confirm revocation with Google (the local entry is removed "
            "anyway); revoke hoot's access at https://myaccount.google.com/permissions",
        ),
    ],
)
def test_logout_google_reports_revocation(
    genv: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    result: tuple[bool, bool],
    expected: str,
) -> None:
    monkeypatch.setattr(auth, "logout_detail", lambda config: result)
    assert main(["logout", "--account", "gmail"]) == 0
    out = capsys.readouterr().out
    assert "Signed out (account gmail)" in out
    assert expected in out
    assert "https://myaccount.google.com/permissions" in out


def test_logout_google_not_signed_in(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(auth, "logout_detail", lambda config: (False, False))
    assert main(["logout"]) == 0
    out = capsys.readouterr().out
    assert "Not signed in" in out and "revoked" not in out


def test_status_google(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    st = auth.AuthStatus(
        "user@example.com",
        frozenset({"https://www.googleapis.com/auth/gmail.readonly"}),
        datetime(2026, 11, 2, tzinfo=UTC),
        (),
    )
    seen: list[str] = []

    def fake_status(config: Config) -> auth.AuthStatus:
        seen.append(config.provider)
        return st

    monkeypatch.setattr(auth, "status", fake_status)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert seen == ["google"]
    assert "Provider: google" in out and "Account: user@example.com" in out


def test_status_google_not_signed_in_hint(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(auth, "status", lambda config: auth.AuthStatus(None, frozenset(), None, ()))
    assert main(["status", "--account", "gmail"]) == 0
    assert "hoot login --provider google --account gmail" in capsys.readouterr().out


def test_google_auth_error_message(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(config: Config) -> auth.AuthStatus:
        raise auth.AuthError("auth_required", "gmail", provider="google", hint="google_refresh")

    monkeypatch.setattr(auth, "status", boom)
    assert main(["status", "--account", "gmail"]) == 1
    err = capsys.readouterr().err
    assert "hoot login --account gmail --provider google" in err and "7 days" in err


def test_google_secret_invalid_not_echoed(
    genv: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOOT_GOOGLE_CLIENT_SECRET", "bad secret value")
    assert main(["status"]) == 1
    err = capsys.readouterr().err
    assert "HOOT_GOOGLE_CLIENT_SECRET" in err and "bad secret value" not in err


def test_tty_restored_uses_dev_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    import pty
    import termios

    import hoot.cli as cli

    master, slave = pty.openpty()
    opened: list[str] = []
    real_open = os.open

    def fake_open(path: str, flags: int, *a: object) -> int:
        if path == "/dev/tty":
            opened.append(path)
            return os.dup(slave)
        return real_open(path, flags, *a)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", fake_open)
    try:
        before = termios.tcgetattr(slave)
        with cli._tty_restored():
            mode = termios.tcgetattr(slave)
            mode[3] &= ~termios.ECHO  # what a pending getpass leaves behind
            termios.tcsetattr(slave, termios.TCSANOW, mode)
        assert opened == ["/dev/tty"]
        assert termios.tcgetattr(slave)[3] == before[3]
    finally:
        os.close(master)
        os.close(slave)


def test_tty_restored_without_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    import hoot.cli as cli

    def no_tty(path: str, flags: int, *a: object) -> int:
        raise OSError("no controlling terminal")

    monkeypatch.setattr("os.open", no_tty)
    with cli._tty_restored():  # falls back to stdin (not a tty under pytest): no error
        pass
