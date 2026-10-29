"""Command-line entry point: ``hoot login | logout | status | serve | --version``.

``login``/``logout``/``status`` take ``--account NAME``; ``serve`` is bound by
``HOOT_ACCOUNT`` (ADR-20261028-multi-account).

See docs/architecture/core-components/CC-cli.md. Exit codes: 0 ok, 1 runtime
error, 2 usage. Errors are printed as fixed messages; token material is never
printed. Interactive output (device-code prompt, errors) goes to stderr.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import replace

from hoot import __version__, auth
from hoot.config import ACCOUNT_RULE, Config, ConfigError, load_config, validate_account
from hoot.logging import setup_logging

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


def _err(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _cmd_login(config: Config, args: argparse.Namespace) -> int:
    username = auth.login(config, _err, expect=args.expect)
    who = f" ({config.account})" if config.account else ""
    _err(f"Signed in as {username}{who}." if username else f"Signed in{who}.")
    return EXIT_OK


def _cmd_logout(config: Config, args: argparse.Namespace) -> int:
    removed = auth.logout(config)
    who = f" ({config.account})" if config.account else ""
    print(f"Signed out{who} (local token cache removed)." if removed else f"Not signed in{who}.")
    print(f"To revoke consent, visit {auth.CONSENT_URL}")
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
    st = auth.status(config)
    login_cmd = f"hoot login --account {config.account}" if config.account else "hoot login"
    if st.username is None and not st.granted_scopes:
        print(f"Not signed in. Run `{login_cmd}`.")
    else:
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
DEFAULT_LABEL = "(default)"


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
        if name == "login":
            cmd.add_argument(
                "--expect",
                metavar="ADDRESS",
                help="refuse (store nothing) unless the signed-in address matches",
            )
    return parser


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
        config = load_config()
        if args.command in ACCOUNT_COMMANDS:
            config = replace(config, account=args.account)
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
