# CC-config: Configuration

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/config.py`, `tests/test_config.py`
- **Related ADRs:** ADR-20261026-scope-capability-model, ADR-20261026-auth-token-storage, ADR-20261028-multi-account, ADR-20261029-mail-mark, ADR-20261107-mail-move

## Purpose
Single typed source of runtime settings from environment variables.

## Touch triggers
New work touches this component if it:
- adds/renames an env var
- adds a capability flag

## Rules
- MUST read config only from env (this version)
- MUST validate strictly and fail with secret-free messages
- MUST NOT hard-code a client ID
- MUST parse flags as exact true/false

## Interfaces
`load_config() -> Config`; env: `HOOT_CLIENT_ID` (GUID, normalised to lowercase), `HOOT_TIMEZONE` (IANA, default `UTC`), `HOOT_LOG_LEVEL` (one of `DEBUG`/`INFO`/`WARNING`/`ERROR`, case-insensitive, default `WARNING`), `HOOT_ALLOW_CALENDAR_WRITE` (`true`/`false`), `HOOT_ALLOW_MAIL_MARK` (`true`/`false`, → `Config.allow_mail_mark`), `HOOT_KEYRING_TIMEOUT` (decimal seconds matching `^\d+(\.\d+)?$`, inclusive bounds 0.5–60, default 5), `HOOT_ACCOUNT` (account name bound to `hoot serve`; surrounding whitespace stripped, then full match `ACCOUNT_RE` = `^[a-z0-9][a-z0-9-]{0,39}$`, no lowercasing; empty/unset → `None` = legacy entry; stored as `Config.account`). `validate_account(name) -> name` raises `ConfigError` without echoing the value (used by the CLI `--account` flag). Errors raise `ConfigError(Exception)` naming the variable, never its value, with no exception chaining. `enabled_capabilities(config)` returns `mail.read`, `calendar.read`, plus `mail.mark` iff `allow_mail_mark` (never `calendar.write`). `CAPABILITY_SCOPES`: `mail.mark` → `Mail.ReadWrite`. `capability_scopes(caps)` = every scope of `caps` + `offline_access` (the over-scope allowance); `required_scopes(caps)` = the same minus scopes implied by another one (`SCOPE_IMPLIES`: `Mail.ReadWrite` ⊃ `Mail.Read`), i.e. what login requests. `HOOT_GOOGLE_CALENDARS` → `Config.google_calendars: tuple[CalendarRef(id, alias), ...]` (default `(CalendarRef("primary"),)`; `CalendarRef.label` = alias else id): ≤`MAX_CALENDARS` (10) comma-separated `id` / `alias=id` entries, ids `CALENDAR_ID_RE` = `[A-Za-z0-9][A-Za-z0-9@.#_+\-]{0,253}`, aliases `CALENDAR_ALIAS_RE` = `[a-z0-9][a-z0-9-]{0,31}`, all aliases and ids distinct; `parse_calendars(value)` raises `ConfigError` naming the variable and entry number only. Parsed only for provider `google`; for `microsoft` it is ignored with one WARNING (name only).

## Expectations & invariants
- Config is immutable after load
- `HOOT_ALLOW_CALENDAR_WRITE` is accepted but inert in this version (status warns)
- Read-only config (no `HOOT_ALLOW_MAIL_MARK`) requests exactly `Mail.Read`, `Calendars.Read`, `offline_access`

## Testing
`just test` — `tests/test_config.py`

## Amendments
- 2026-11-07 (#58, ADR-20261107-mail-move): `HOOT_ALLOW_MAIL_MOVE` (`true`/`false` → `Config.allow_mail_move`) and
  `HOOT_MAIL_MOVE_FOLDERS` → `Config.mail_move_folders: tuple[str, ...]` (default `()`): ≤`MAX_MOVE_FOLDERS` (10)
  comma-separated entries, each fullmatching `MAIL_FOLDER_NAME_RE` (1–64 ASCII letters, digits, space, `-`, `_`,
  `.`; no leading/trailing space; each entry stripped first, so `" a , b "` → `("a", "b")`), distinct by `casefold`; `parse_move_folders(value)` raises
  `ConfigError` naming the variable and entry number only. Ignored with one WARNING for provider `google`.
  `CAP_MAIL_MOVE = "mail.move"` → `Mail.ReadWrite` (Microsoft only; no `GOOGLE_CAPABILITY_SCOPES` entry);
  `MAIL_READWRITE_CAPS = {mail.mark, mail.move}`. `enabled_capabilities` adds `mail.move` iff flag AND provider
  `microsoft` AND non-empty folders.
- 2026-11-07 (#60, ADR-20261107-mail-move Amendments): `HOOT_MAIL_MOVE_FOLDERS` is parsed for both providers
  (Gmail user-label names on Google, same validation; no longer ignored for Google). `GOOGLE_CAPABILITY_SCOPES`
  maps `mail.move` → `gmail.modify` (shared with `mail.mark`); `enabled_capabilities` adds `mail.move` iff flag AND
  non-empty folders (any provider). Google move-only, mark-only and both request `gmail.modify` +
  `calendar.events.readonly` (`GOOGLE_SCOPE_IMPLIES` drops `gmail.readonly`).

## Exceptions
- Deviations require an ADR update approved by the owner.
