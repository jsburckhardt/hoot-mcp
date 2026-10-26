# CC-config: Configuration

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/config.py`, `tests/test_config.py`
- **Related ADRs:** ADR-20261026-scope-capability-model, ADR-20261026-auth-token-storage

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
`load_config() -> Config`; env: `HOOT_CLIENT_ID`, `HOOT_TIMEZONE` (IANA, default `UTC`), `HOOT_LOG_LEVEL`, `HOOT_ALLOW_CALENDAR_WRITE`, `HOOT_KEYRING_TIMEOUT` (seconds, default 5).

## Expectations & invariants
- Config is immutable after load
- `HOOT_ALLOW_CALENDAR_WRITE` is accepted but inert in v1 (status warns)

## Testing
`just test` — `tests/test_config.py`

## Exceptions
- Deviations require an ADR update approved by the owner.
