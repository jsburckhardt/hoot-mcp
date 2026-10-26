# CC-auth: Authentication and token storage

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/auth/**`, `tests/auth/**`
- **Related ADRs:** ADR-20261026-auth-token-storage, ADR-20261026-scope-capability-model

## Purpose
Obtains and refreshes Graph access tokens for a personal account without plaintext persistence.

## Touch triggers
New work touches this component if it:
- touches MSAL, scopes, token cache or keyring
- changes login/logout/status behaviour

## Rules
- MUST use authority `consumers` and device code flow for login
- MUST store the cache only in a secure keyring backend; fail closed otherwise
- MUST NOT log, print or return token material
- MUST request exactly the scopes of enabled capabilities
- MUST NOT start interactive flows from the server
- MUST run MSAL calls via `asyncio.to_thread` under one lock
- MUST read granted scopes from MSAL results, never decode tokens
- MUST time out keyring access (`auth_required` on failure)
- MUST keep `enable_pii_log=False`

## Interfaces
Package `hoot.auth` (as built in #6):
- `login(config, prompt: Callable[[str], None]) -> str | None` — device code flow; `prompt` gets only "open «URI» and enter the code «code»"; returns username.
- `logout(config) -> bool` — deletes keyring entry (service `hoot-mcp`, username = client id); False if none. Consent is not revoked (`CONSENT_URL`).
- `status(config) -> AuthStatus(username, granted_scopes, expires_at, warnings)` — reads the cache only (no network). Warnings: `HOOT_ALLOW_CALENDAR_WRITE` set but inert in v1; granted scopes exceed enabled ones (links https://account.live.com/consent/Manage).
- `async get_access_token(config) -> str` — `acquire_token_silent` via `asyncio.to_thread` under one `asyncio.Lock` per event loop; cache written back only if `has_state_changed`.
- `granted_scopes(config) -> frozenset[str]` — from the token response `scope` as MSAL stores it (AccessToken entry `target`); `https://graph.microsoft.com/` prefix stripped.
- `request_scopes(config) -> list[str]` — `required_scopes(enabled_capabilities(config))` minus `RESERVED_SCOPES` (`offline_access`, `openid`, `profile`): msal 1.39.0 `_decorate_scope` raises `ValueError` if they are passed and adds them itself.
- `is_secure_backend(backend) -> bool`; refuses `fail`, `null`, plaintext/file/`keyrings.alt` backends and chainers that are empty or contain any insecure backend.
- `AuthError(code)` with fixed messages; codes: `auth_required` (not signed in, `invalid_grant`/`interaction_required`/no refresh token, keyring timeout or error, corrupt cache), `keyring_insecure`, `login_failed`, `auth_failed` (unexpected MSAL/network exception). Raised `from None`.
- Modules: `core.py` (MSAL), `store.py` (keyring + timeout via daemon thread), `errors.py`. Tests replace `core._build_app` with a fake app.

## Expectations & invariants
- No token bytes ever reach stdout/stderr
- Insecure keyring backend → error

## Testing
Fake MSAL app + in-memory secure keyring backend; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
