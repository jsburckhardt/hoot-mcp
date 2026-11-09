# CC-auth: Authentication and token storage

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/auth/**`, `tests/auth/**`
- **Related ADRs:** ADR-20261026-auth-token-storage, ADR-20261026-scope-capability-model, ADR-20261028-multi-account, ADR-20261029-mail-mark, ADR-20261107-mail-move

## Purpose
Obtains and refreshes Graph access tokens for a personal account without plaintext persistence.

## Touch triggers
New work touches this component if it:
- touches MSAL, scopes, token cache or keyring
- changes login/logout/status behaviour

## Rules
- MUST use authority `consumers` and device code flow for login
- MUST store the cache only in an allowlisted keyring backend (exact classes `keyring.backends.SecretService.Keyring`, `keyring.backends.libsecret.Keyring`, `keyring.backends.macOS.Keyring`, or a plain `ChainerBackend` whose members are all allowlisted and non-empty); fail closed otherwise
- MUST NOT log, print or return token material
- MUST request exactly the scopes of enabled capabilities
- MUST NOT start interactive flows from the server
- MUST run MSAL calls via `asyncio.to_thread` under one lock
- MUST read granted scopes from MSAL results, never decode tokens
- MUST run keyring calls one at a time on a worker bounded by `keyring_timeout`; while a timed-out call is still running every new call fails fast (`keyring_unavailable`), so no stale write lands after a newer one
- MUST support exactly one cached account per keyring entry; `login` starts from an empty cache (replaces the previous sign-in of that account only)
- MUST keep one keyring entry per (client id, account): legacy `«client_id»` (no account), named `«client_id»:«account»`, non-secret index `«client_id»/index` (JSON list of sorted unique names). Account names match `^[a-z0-9][a-z0-9-]{0,39}$`, re-checked in `store.entry_name`
- MUST read/write only `config.account`'s entry for silent acquisition, status and granted scopes — no fallback to another entry; refresh write-backs do not touch the index and write only if the entry still exists (same worker call), else `auth_required` — never resurrecting a logged-out account
- MUST update the index in the same keyring worker call as the login save / logout delete; login re-reads and merges after writing its entry (repairs a missing/corrupt index); MUST drop malformed index data and invalid names on read
- `login(..., expect=ADDRESS)` MUST compare case-insensitively and store nothing (no entry, no index write) on mismatch
- Token refresh is serialised within ONE process only (asyncio lock per loop + keyring busy lock). There is no cross-process file lock: running `hoot login` while a server refreshes, or two servers with the same client id, can lose the last write; re-run `hoot login` if that happens
- MUST keep `enable_pii_log=False`

## Interfaces
Package `hoot.auth` (as built in #6):
- `login(config, prompt: Callable[[str], None]) -> str | None` — device code flow; `prompt` gets only "open «URI» and enter the code «code»"; returns username.
- `login(config, prompt, expect=None)` — signs in `config.account` (None = legacy entry); with `expect`, `preferred_username` must equal it case-insensitively (missing → mismatch) else `account_mismatch`, nothing stored.
- `logout(config) -> bool` — deletes `config.account`'s keyring entry (service `hoot-mcp`) and its index row; False if no entry. Consent is not revoked (`CONSENT_URL`).
- `known_accounts(config) -> list[str]` — validated names from the index; `has_legacy_entry(config) -> bool` (presence check only, the value is discarded); `index_unreadable(config) -> bool` (index exists but yields no valid name).
- `AuthError(code, account=None)` — with an account the message is prefixed `[account NAME]` and says `hoot login --account NAME`. `login`/`status`/`granted_scopes`/silent acquisition re-raise with `config.account`.
- `store`: `entry_name(client_id, account)`, `index_name(client_id)`, `load/save/delete(client_id, account, ...)`, `list_accounts(client_id, timeout)`, `index_unreadable(client_id, timeout)`.
- `status(config) -> AuthStatus(username, granted_scopes, expires_at, warnings)` — reads the cache only (no network); scopes and expiry come from the newest AccessToken entry matching the single account's `home_account_id`/`environment`/`realm`. More than one cached account → `auth_required`. Warnings: `HOOT_ALLOW_CALENDAR_WRITE` set but inert in this version; `HOOT_ALLOW_MAIL_MARK` set but `Mail.ReadWrite` not granted (names `hoot login --account NAME`); granted scopes exceed `capability_scopes(enabled)` (links https://account.live.com/consent/Manage).
- `async get_access_token(config) -> str` — `acquire_token_silent` via `asyncio.to_thread` under one `asyncio.Lock` per event loop; cache written back only if `has_state_changed`. Requests `request_scopes` of the config, except that with `HOOT_ALLOW_MAIL_MARK` set but `Mail.ReadWrite` not in the cached grant it requests the read-only scopes (so reads keep working until re-consent). Account selection: exactly one cached account, else `auth_required`.
- `granted_scopes(config) -> frozenset[str]` — newest matching entry (as `status`), from the token response `scope` as MSAL stores it (AccessToken entry `target`); `https://graph.microsoft.com/` prefix stripped.
- `request_scopes(config) -> list[str]` — `required_scopes(enabled_capabilities(config))` (with `HOOT_ALLOW_MAIL_MARK`: `Mail.ReadWrite` instead of `Mail.Read`) minus `RESERVED_SCOPES` (`offline_access`, `openid`, `profile`): msal 1.39.0 `_decorate_scope` raises `ValueError` if they are passed and adds them itself. Empty result → `ConfigError` (before any device flow).
- `is_secure_backend(backend) -> bool` — exact-class allowlist `store.ALLOWED_BACKENDS` (see Rules); everything else is refused, including Windows, subclasses, third-party backends of any priority and `PYTHON_KEYRING_BACKEND` overrides to other classes.
- `AuthError(code)` with fixed messages, raised `from None`. Codes:
  - `auth_required` — not signed in, no/several cached accounts, corrupt cache, silent result `None` or error `invalid_grant`/`interaction_required`/`consent_required`.
  - `auth_failed` — any other MSAL error dict, non-dict result, or MSAL/network exception.
  - `keyring_unavailable` — keyring timeout, busy (previous call still running) or error, incl. saving after a successful login: "OS keyring is locked or unreachable; unlock it and retry."
  - `keyring_insecure` — backend not allowlisted.
  - `login_failed` — device flow not started or not completed.
  - `account_mismatch` — `--expect` differs from the signed-in username; nothing was stored.
- Modules: `core.py` (MSAL), `store.py` (keyring allowlist + bounded single-flight daemon worker), `errors.py`.

## Expectations & invariants
- No token bytes ever reach stdout/stderr
- Insecure keyring backend → error
- A server bound to account A never reads or writes the entry of account B or the legacy entry
- The index never contains token data

## Testing
Fake MSAL app (replaces `core._build_app`) + in-memory keyring allowlisted per test; plus a real `msal.PublicClientApplication` with an injected stub `http_client` answering the consumers openid-configuration, instance discovery, devicecode and token endpoints (unhandled requests fail the test). `just test`.

## Amendments
- 2026-11-02 (#42 implementation):
  - Provider dispatch on `config.provider` for `get_access_token`, `granted_scopes`, `status`, `login`, `logout`.
  - `login(config, prompt, expect=None, *, read_paste=None, open_browser=False)`: Google-only arguments are
    keyword-only; Microsoft ignores them.
  - `logout_detail(config) -> tuple[bool, bool | None]` (removed, revoked; `None` = Microsoft never revokes);
    `logout(config) -> bool` keeps its signature. `consent_url(config)` returns the provider's consent page
    (Microsoft account consent page / Google `myaccount.google.com/permissions`).
  - `AuthError(code, account=None, *, provider="microsoft", hint=None)`: the message names the provider and its
    login command; `hint` is a fixed key (e.g. the Google 7-day Testing expiry) — never server text.
- 2026-11-07 (#58, ADR-20261107-mail-move): silent refresh drops BOTH `allow_mail_mark` and `allow_mail_move` when
  the cache lacks `Mail.ReadWrite` (`MAIL_READWRITE_CAPS`); `status` warns per flagged write tool whose
  `Mail.ReadWrite` is missing, and when `HOOT_ALLOW_MAIL_MOVE` is set with an empty `HOOT_MAIL_MOVE_FOLDERS`. Google
  `status` warns that `HOOT_ALLOW_MAIL_MOVE` has no effect.
- 2026-11-07 (#60): superseded for Google — see CC-google-auth Amendments (#60). `hoot login --provider google`
  prints the gmail.modify warning when `mail.mark` or `mail.move` is enabled (`MAIL_READWRITE_CAPS`).

## Exceptions
- Deviations require an ADR update approved by the owner.
