# CC-cli: Command-line interface

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/cli.py`, `tests/test_cli.py`
- **Related ADRs:** ADR-20261026-stdio-transport, ADR-20261026-auth-token-storage, ADR-20261028-multi-account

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
- `--account NAME` on `login`/`logout`/`status` (validated by `config.validate_account`; invalid → argparse usage error, exit 2, value not echoed). These commands do not parse or validate `HOOT_ACCOUNT` (`load_config(parse_account=False)`), so a malformed value never fails them; if it is set and differs from `--account` they warn on stderr: `hoot: warning: HOOT_ACCOUNT=«name|(invalid name)» is ignored by \`hoot CMD\` (it binds only \`hoot serve\`); using «--account NAME|the (default) account».` Without `--account` they use the legacy entry. `serve` has no `--account`: it is bound by `HOOT_ACCOUNT` only.
- `hoot login [--account NAME] [--expect ADDRESS]` — device-code prompt and result on stderr; `--expect` mismatch → `hoot: «account_mismatch message»`, exit 1, nothing stored.
- `hoot logout [--account NAME]` — stdout: `Signed out (account «name»): local token cache removed.` or `Not signed in (account «name»).` (the unnamed account is labelled `(default)` once named accounts exist; otherwise the v0.1 wording without a label) + consent revocation URL.
- `hoot status --account NAME` — stdout: `Account name:`, account, granted scopes, access-token expiry (ISO 8601 UTC), `Warning:` lines.
- `hoot status` — if named accounts exist: `Accounts:` then `  (default): «address»` (only if the legacy entry exists) and `  «name»: «address» | not signed in` per indexed name — addresses only, no scopes/tokens. Otherwise the v0.1 detailed status of the legacy entry; if the index entry exists but is corrupt/empty, it is preceded by a `Note:` that named accounts cannot be listed (the keyring cannot be enumerated), pointing to `hoot status --account NAME` and `hoot login --account NAME` (which repairs the index).
- `hoot --version` / `-V`; `hoot` without a command → usage on stderr, exit 2.
- `ConfigError` → `hoot: configuration error: «message»`; `AuthError` → `hoot: «fixed message»`; any other exception → `hoot: unexpected error` (exception text never printed); all exit 1.
- `serve`: reads granted scopes via `auth.granted_scopes` for `HOOT_ACCOUNT` (empty if signed out) and runs `hoot.server.run_stdio`; prints nothing to stdout itself.

## Expectations & invariants
- Exit codes: 0 ok, 1 runtime error, 2 usage

## Testing
`just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
