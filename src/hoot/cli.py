"""Command-line entry point: ``hoot login | logout | status | serve | --version``.

See docs/architecture/core-components/CC-cli.md. Exit codes: 0 ok, 1 runtime
error, 2 usage. Errors are printed as fixed messages; token material is never
printed. Interactive output (device-code prompt, errors) goes to stderr.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from hoot import __version__, auth
from hoot.config import Config, ConfigError, load_config
from hoot.logging import setup_logging

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


def _err(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _cmd_login(config: Config) -> int:
    username = auth.login(config, _err)
    _err(f"Signed in as {username}." if username else "Signed in.")
    return EXIT_OK


def _cmd_logout(config: Config) -> int:
    removed = auth.logout(config)
    print("Signed out (local token cache removed)." if removed else "Not signed in.")
    print(f"To revoke consent, visit {auth.CONSENT_URL}")
    return EXIT_OK


def _cmd_status(config: Config) -> int:
    st = auth.status(config)
    if st.username is None and not st.granted_scopes:
        print("Not signed in. Run `hoot login`.")
    else:
        print(f"Account: {st.username or 'unknown'}")
        print(f"Granted scopes: {' '.join(sorted(st.granted_scopes)) or 'none'}")
        expiry = st.expires_at.isoformat() if st.expires_at else "unknown"
        print(f"Access token expires: {expiry}")
    for warning in st.warnings:
        print(f"Warning: {warning}")
    return EXIT_OK


# --- Auth commands (#6) ---------------------------------------------------------
COMMANDS: dict[str, tuple[str, Callable[[Config], int]]] = {
    "login": ("Sign in with the device code flow", _cmd_login),
    "logout": ("Remove the cached tokens from the OS keyring", _cmd_logout),
    "status": ("Show account, granted scopes and token expiry", _cmd_status),
}


def _cmd_serve(config: Config) -> int:
    """Run the MCP server over stdio. stdout is protocol-only: print nothing here."""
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
        sub.add_parser(name, help=help_text)
    return parser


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
        return COMMANDS[args.command][1](config)
    except ConfigError as exc:  # messages name variables, never values
        _err(f"hoot: configuration error: {exc}")
    except auth.AuthError as exc:  # fixed messages only
        _err(f"hoot: {exc}")
    except KeyboardInterrupt:
        _err("hoot: interrupted")
    except Exception:  # never echo exception text: it may carry sensitive data
        _err("hoot: unexpected error")
    return EXIT_ERROR
