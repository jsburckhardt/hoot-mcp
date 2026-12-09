"""Command-line entry point: ``hoot login | logout | status | serve | --version``.

``login``/``logout``/``status`` take ``--account NAME``; ``serve`` is bound by
``HOOT_ACCOUNT`` (ADR-20261028-multi-account).

See docs/architecture/core-components/CC-cli.md. Exit codes: 0 ok, 1 runtime
error, 2 usage. Errors are printed as fixed messages; token material is never
printed. Interactive output (device-code prompt, errors) goes to stderr.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import os
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

from hoot import __version__, auth
from hoot.config import (
    ACCOUNT_RE,
    ACCOUNT_RULE,
    ENV_ACCOUNT,
    ENV_ALLOW_MAIL_MARK,
    ENV_ALLOW_MAIL_MOVE,
    ENV_PROVIDER,
    MAIL_READWRITE_CAPS,
    PROVIDER_GOOGLE,
    PROVIDER_MICROSOFT,
    PROVIDERS,
    Config,
    ConfigError,
    enabled_capabilities,
    load_config,
    validate_account,
    validate_provider,
)
from hoot.logging import setup_logging

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


def _err(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


GOOGLE_MODIFY_WARNING = (
    f"hoot: WARNING: {ENV_ALLOW_MAIL_MARK} and/or {ENV_ALLOW_MAIL_MOVE} is set, so Google "
    "is asked for gmail.modify. That scope also allows composing, SENDING and trashing "
    "mail as you. hoot only ever sends the exact mark read/unread and configured-label "
    "move requests, but anyone holding this token could send mail. Unset the flags for "
    "read-only access (gmail.readonly)."
)
PASTE_PROMPT = "Or paste the redirected URL here (input hidden), then Enter: "


def _read_paste() -> str:
    """Pasted redirect URL without echo (not in scrollback); prompt on stderr."""
    return getpass.getpass(PASTE_PROMPT, stream=sys.stderr)


@contextlib.contextmanager
def _tty_restored() -> Iterator[None]:
    """Restore the terminal mode afterwards: a pending ``getpass`` (paste fallback on a
    daemon thread) may still have echo turned off when the loopback wins.

    ``getpass`` turns echo off on ``/dev/tty`` when it can open it, so that is the
    descriptor saved and restored; stdin is the fallback (no controlling terminal).
    """
    try:
        import termios
    except ImportError:  # no termios (Windows): nothing to restore
        yield
        return
    owned: int | None = None
    fd: int | None = None
    saved: list[Any] | None = None
    try:
        owned = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        fd = owned
    except OSError:
        with contextlib.suppress(Exception):
            fd = sys.stdin.fileno()
    if fd is not None:
        try:
            saved = termios.tcgetattr(fd)
        except Exception:  # not a tty
            saved = None
    try:
        yield
    finally:
        if fd is not None and saved is not None:
            with contextlib.suppress(Exception):
                termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        if owned is not None:
            with contextlib.suppress(OSError):
                os.close(owned)


def _cmd_login(config: Config, args: argparse.Namespace) -> int:
    if config.provider == PROVIDER_GOOGLE:
        if enabled_capabilities(config) & MAIL_READWRITE_CAPS:  # both need gmail.modify
            _err(GOOGLE_MODIFY_WARNING)
        with _tty_restored():
            username = auth.login(
                config,
                _err,
                expect=args.expect,
                read_paste=_read_paste,
                open_browser=args.browser,
            )
    else:
        if args.browser:
            _err("hoot: warning: --browser applies to --provider google only; ignored.")
        username = auth.login(config, _err, expect=args.expect)
    who = f" ({config.account})" if config.account else ""
    _err(f"Signed in as {username}{who}." if username else f"Signed in{who}.")
    return EXIT_OK


def _logout_label(config: Config) -> str | None:
    """Account name for messages; ``(default)`` for the unnamed one once named ones exist."""
    if config.account is not None:
        return config.account
    try:
        return DEFAULT_LABEL if auth.known_accounts(config) else None
    except auth.AuthError:
        return None


def _cmd_logout(config: Config, args: argparse.Namespace) -> int:
    revoked: bool | None = None
    if config.provider == PROVIDER_GOOGLE:
        removed, revoked = auth.logout_detail(config)
    else:
        removed = auth.logout(config)
    label = _logout_label(config)
    who = " (default account)" if label == DEFAULT_LABEL else f" (account {label})" if label else ""
    print(f"Signed out{who}: local token cache removed." if removed else f"Not signed in{who}.")
    if removed and revoked is not None:
        print(
            "Google access revoked."
            if revoked
            else "Could not confirm revocation with Google (the local entry is removed anyway); "
            f"revoke hoot's access at {auth.consent_url(config)}"
        )
    print(f"To revoke consent, visit {auth.consent_url(config)}")
    return EXIT_OK


def _username(config: Config) -> str:
    try:
        st = auth.status(config)
        if st.username is None and not st.granted_scopes:
            return "not signed in"
        return st.username or "signed in (address unknown)"
    except auth.AuthError as exc:
        if exc.code != "auth_required":
            raise
        return "not signed in"


def _status_list(config: Config, names: list[str]) -> int:
    """Every known account -> signed-in address only (no scopes, no token data)."""
    rows: list[tuple[str, str]] = []
    if auth.has_legacy_entry(config):
        rows.append((DEFAULT_LABEL, _username(replace(config, account=None))))
    for name in names:
        rows.append((name, _username(replace(config, account=name))))
    print("Accounts:")
    for name, who in rows:
        print(f"  {name}: {who}")
    print("Details: hoot status --account NAME")
    return EXIT_OK


def _cmd_status(config: Config, args: argparse.Namespace) -> int:
    if config.account is None:
        names = auth.known_accounts(config)
        if names:  # named accounts exist: list them all
            return _status_list(config, names)
        # v0.1 behaviour: only the unnamed (legacy) account -> detailed status
        if auth.index_unreadable(config):
            print(INDEX_NOTE)
    st = auth.status(config)
    login_cmd = "hoot login"
    if config.provider != PROVIDER_MICROSOFT:
        login_cmd += f" --provider {config.provider}"
    if config.account:
        login_cmd += f" --account {config.account}"
    if st.username is None and not st.granted_scopes:
        print(f"Not signed in. Run `{login_cmd}`.")
    else:
        if config.provider != PROVIDER_MICROSOFT:
            print(f"Provider: {config.provider}")
        if config.account is not None:
            print(f"Account name: {config.account}")
        print(f"Account: {st.username or 'unknown'}")
        print(f"Granted scopes: {' '.join(sorted(st.granted_scopes)) or 'none'}")
        expiry = st.expires_at.isoformat() if st.expires_at else "unknown"
        print(f"Access token expires: {expiry}")
    for warning in st.warnings:
        print(f"Warning: {warning}")
    return EXIT_OK


# --- Auth commands (#6, accounts #38) -------------------------------------------------
Handler = Callable[[Config, argparse.Namespace], int]
COMMANDS: dict[str, tuple[str, Handler]] = {
    "login": ("Sign in with the device code flow", _cmd_login),
    "logout": ("Remove the cached tokens from the OS keyring", _cmd_logout),
    "status": ("List accounts, or show one account's scopes and token expiry", _cmd_status),
}
# Commands taking --account. Without it they use the legacy/default entry
# (status: lists all accounts once any named account exists). HOOT_ACCOUNT
# only binds `serve`.
ACCOUNT_COMMANDS = frozenset({"login", "logout", "status"})
# Commands taking --provider (default: HOOT_PROVIDER, else microsoft).
PROVIDER_COMMANDS = ACCOUNT_COMMANDS
DEFAULT_LABEL = "(default)"
INDEX_NOTE = (
    "Note: the account index is unreadable, so named accounts cannot be listed "
    "(the keyring cannot be enumerated). Check one with `hoot status --account NAME`; "
    "`hoot login --account NAME` repairs the index."
)


def _warn_hoot_account(command: str, account: str | None) -> None:
    """Stderr warning when HOOT_ACCOUNT differs from --account (it binds only `serve`).

    Prints account names only, and never the raw value of an invalid HOOT_ACCOUNT.
    """
    raw = (os.environ.get(ENV_ACCOUNT) or "").strip()
    if not raw or raw == account:
        return
    env_name = raw if ACCOUNT_RE.fullmatch(raw) else "(invalid name)"
    target = f"--account {account}" if account else f"the {DEFAULT_LABEL} account"
    _err(
        f"hoot: warning: {ENV_ACCOUNT}={env_name} is ignored by `hoot {command}` "
        f"(it binds only `hoot serve`); using {target}."
    )


def _warn_hoot_provider(command: str, provider: str | None) -> None:
    """Stderr warning when --provider differs from HOOT_PROVIDER (which binds `serve`)."""
    if provider is None:
        return
    raw = (os.environ.get(ENV_PROVIDER) or "").strip().lower() or PROVIDER_MICROSOFT
    if raw == provider:
        return
    env_name = raw if raw in PROVIDERS else "(invalid name)"
    _err(
        f"hoot: warning: `hoot {command} --provider {provider}` differs from "
        f"{ENV_PROVIDER}={env_name}, which `hoot serve` uses."
    )


def _cmd_serve(config: Config, args: argparse.Namespace) -> int:
    """Run the MCP server over stdio. stdout is protocol-only: print nothing here.

    Bound to exactly ``HOOT_ACCOUNT`` (or the legacy entry): only that keyring
    entry is ever read or written; there is no fallback to another account.
    """
    import anyio

    from hoot.server import run_stdio
    from hoot.tools.deps import make_deps

    try:
        scopes = auth.granted_scopes(config)
    except auth.AuthError:
        scopes = frozenset()  # not signed in: read tools still register and return auth_required
    anyio.run(run_stdio, config, scopes, make_deps(config))
    return EXIT_OK


# --- Server command (#7) ----------------------------------------------------------
COMMANDS["serve"] = ("Run the MCP server over stdio (used by MCP clients)", _cmd_serve)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hoot", description="hoot MCP server")
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    sub = parser.add_subparsers(dest="command", metavar="{" + ",".join(COMMANDS) + "}")
    for name, (help_text, _) in COMMANDS.items():
        cmd = sub.add_parser(name, help=help_text)
        if name in ACCOUNT_COMMANDS:
            cmd.add_argument(
                "--account",
                type=_account_arg,
                metavar="NAME",
                help=f"named account ({ACCOUNT_RULE}); default: the unnamed account",
            )
        if name in PROVIDER_COMMANDS:
            cmd.add_argument(
                "--provider",
                type=_provider_arg,
                metavar="{" + ",".join(sorted(PROVIDERS)) + "}",
                help=f"account provider; default: {ENV_PROVIDER}, else microsoft",
            )
        if name == "login":
            cmd.add_argument(
                "--expect",
                metavar="ADDRESS",
                help="refuse (store nothing) unless the signed-in address matches",
            )
            cmd.add_argument(
                "--browser",
                action="store_true",
                help="google: open the sign-in URL in the default browser (default: print only)",
            )
    return parser


def _provider_arg(value: str) -> str:
    try:
        return validate_provider(value)
    except ConfigError:  # message never echoes the value
        raise argparse.ArgumentTypeError(f"must be one of {', '.join(sorted(PROVIDERS))}") from None


def _account_arg(value: str) -> str:
    try:
        return validate_account(value)
    except ConfigError:  # message never echoes the value
        raise argparse.ArgumentTypeError(f"must be {ACCOUNT_RULE}") from None


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else argv
    setup_logging()
    parser = _parser()
    try:
        args = parser.parse_args(args_list)
    except SystemExit as exc:  # argparse: --help -> 0, usage error -> 2
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    if args.version:
        print(f"hoot {__version__}")
        return EXIT_OK
    if args.command is None:
        parser.print_usage(sys.stderr)
        return EXIT_USAGE
    try:
        if args.command in ACCOUNT_COMMANDS:  # HOOT_ACCOUNT binds only `serve`
            _warn_hoot_account(args.command, args.account)
            _warn_hoot_provider(args.command, args.provider)
            config = replace(load_config(parse_account=False), account=args.account)
            if args.provider is not None:
                config = replace(config, provider=args.provider)
        else:
            config = load_config()
        return COMMANDS[args.command][1](config, args)
    except ConfigError as exc:  # messages name variables, never values
        _err(f"hoot: configuration error: {exc}")
    except auth.AuthError as exc:  # fixed messages only
        _err(f"hoot: {exc}")
    except KeyboardInterrupt:
        _err("hoot: interrupted")
    except Exception:  # never echo exception text: it may carry sensitive data
        _err("hoot: unexpected error")
    return EXIT_ERROR
