# CC-cli: Command-line interface

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/cli.py`, `tests/test_cli.py`
- **Related ADRs:** ADR-20261026-stdio-transport, ADR-20261026-auth-token-storage

## Purpose
User entry point: `hoot login | logout | status | serve | --version`.

## Touch triggers
New work touches this component if it:
- adds/changes a subcommand or its output

## Rules
- MUST use stdlib argparse (no CLI dependency)
- `serve` MUST keep stdout protocol-only
- MUST NOT print token material

## Interfaces
Console script `hoot` → `hoot.cli:main(argv) -> int`. Calls `setup_logging()` first.
- `hoot login` — device-code prompt and result on stderr.
- `hoot logout` — stdout: result + consent revocation URL.
- `hoot status` — stdout: account, granted scopes, access-token expiry (ISO 8601 UTC), `Warning:` lines.
- `hoot --version` / `-V`; `hoot` without a command → usage on stderr, exit 2.
- `ConfigError` → `hoot: configuration error: «message»`; `AuthError` → `hoot: «fixed message»`; any other exception → `hoot: unexpected error` (exception text never printed); all exit 1.
- `serve`: reads granted scopes via `auth.granted_scopes` (empty if signed out) and runs `hoot.server.run_stdio`; prints nothing to stdout itself.

## Expectations & invariants
- Exit codes: 0 ok, 1 runtime error, 2 usage

## Testing
`just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
