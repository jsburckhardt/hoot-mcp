# CC-config: Configuration

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/config.py`, `tests/test_config.py`
- **Related ADRs:** ADR-20261026-scope-capability-model, ADR-20261026-auth-token-storage, ADR-20261028-multi-account

## Purpose
Single typed source of runtime settings from environment variables.

## Touch triggers
New work touches this component if it:
- adds/renames an env var
- adds a capability flag

## Rules
- MUST read config only from env (v1)
- MUST validate strictly and fail with secret-free messages
- MUST NOT hard-code a client ID
- MUST parse flags as exact true/false

## Interfaces
`load_config() -> Config`; env: `HOOT_CLIENT_ID` (GUID, normalised to lowercase), `HOOT_TIMEZONE` (IANA, default `UTC`), `HOOT_LOG_LEVEL` (one of `DEBUG`/`INFO`/`WARNING`/`ERROR`, case-insensitive, default `WARNING`), `HOOT_ALLOW_CALENDAR_WRITE` (`true`/`false`), `HOOT_KEYRING_TIMEOUT` (decimal seconds matching `^\d+(\.\d+)?$`, inclusive bounds 0.5–60, default 5), `HOOT_ACCOUNT` (account name bound to `hoot serve`; surrounding whitespace stripped, then full match `ACCOUNT_RE` = `^[a-z0-9][a-z0-9-]{0,39}$`, no lowercasing; empty/unset → `None` = legacy entry; stored as `Config.account`). `validate_account(name) -> name` raises `ConfigError` without echoing the value (used by the CLI `--account` flag). Errors raise `ConfigError(Exception)` naming the variable, never its value, with no exception chaining. `enabled_capabilities()` returns only read capabilities in v1.

## Expectations & invariants
- Config is immutable after load
- `HOOT_ALLOW_CALENDAR_WRITE` is accepted but inert in v1 (status warns)

## Testing
`just test` — `tests/test_config.py`

## Exceptions
- Deviations require an ADR update approved by the owner.
