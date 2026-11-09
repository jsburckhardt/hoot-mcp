# CC-google-auth: Google OAuth (loopback + PKCE) and token refresh

- **Status:** Accepted
- **Type:** component
- **Owns paths:** `src/hoot/google/oauth.py`, `src/hoot/google/loopback.py`, `tests/google/gauth/**`
- **Related ADRs:** ADR-20261102-google-oauth, ADR-20261102-google-provider, ADR-20261026-auth-token-storage, ADR-20261028-multi-account

## Purpose
Sign in a Google account from the CLI with the installed-app flow, and give the server a silently refreshed
access token. Storage itself stays in `hoot.auth.store` (CC-auth).

## Touch triggers
New work touches this component if it:
- changes the authorization URL, PKCE/state handling, the loopback listener or the paste fallback
- changes token exchange, refresh, revocation or what is stored for Google

## Rules
- MUST use authorization code + PKCE `S256` only, `state` from `secrets` (≥32 bytes), compared with `hmac.compare_digest`
- MUST bind the listener to `127.0.0.1` port 0 only; GET `/` only; check `Host`; fixed response page; no request logging; close after the first valid result
- MUST accept the pasted redirect URL only if scheme/host/port/path equal the `redirect_uri`, exactly one `state` and one `code`|`error`; read it with `getpass`; first valid result wins (single use); overall timeout 300 s → `login_failed`
- MUST NOT call `accounts.google.com`, open a browser unless `--browser`, or start any flow from the server
- MUST talk only to `oauth2.googleapis.com/{token,revoke}` and `gmail.googleapis.com/gmail/v1/users/me/profile` through its own guarded `httpx2` client
- MUST NOT log, print or return codes, verifiers, tokens or the client secret; errors are fixed `AuthError` codes raised `from None`
- MUST read granted scopes from token responses (stored `scope`), never decode tokens; no id_token use
- MUST request exactly `request_scopes(config)` for provider google (`gmail.modify` replaces `gmail.readonly` with `HOOT_ALLOW_MAIL_MARK`)
- MUST refresh under the per-loop `asyncio.Lock`, write back only if the entry still exists, replace a rotated refresh token
- `--expect` mismatch MUST store nothing and revoke the new grant best-effort

## Interfaces
- `async login(config, prompt: Callable[[str], None], read_paste: Callable[[], str], *, expect: str | None = None, open_browser: bool = False, timeout: float = 300.0) -> str` — returns the profile address.
- `async logout(config) -> tuple[bool, bool]` — (entry removed, revoked).
- `async get_access_token(config) -> str`; `status(config) -> AuthStatus`; `granted_scopes(config) -> frozenset[str]`.
- `build_auth_url(client_id, redirect_uri, scopes, state, challenge) -> str`; `pkce_pair() -> (verifier, challenge)`; `parse_redirect(url, redirect_uri, state) -> code` (pure, unit-tested).
- `loopback.Listener` context manager: `.redirect_uri`, `await .wait(timeout) -> str` (raw path+query).
- Error codes reused from CC-auth: `auth_required`, `auth_failed`, `login_failed`, `account_mismatch`, `keyring_unavailable`, `keyring_insecure`.

## Expectations & invariants
- No token bytes or client secret ever reach stdout/stderr/logs
- A server bound to (google, client, account) never reads another entry

## Testing
`httpx2.MockTransport` for token/revoke/profile; real listener on 127.0.0.1 in tests (no external network);
forged state, wrong port/host/path, duplicate params, replay, timeout, `error=` paths. `just test`.

## Amendments
- 2026-11-02 (#42 implementation): `logout(config) -> tuple[bool, bool]` is reached through
  `hoot.auth.logout_detail`; errors are `AuthError(code, account, provider="google", hint=...)` (CC-auth
  Amendments). Tests live in `tests/google/gauth/` (a package, so its `fakes` module cannot clash with
  `tests/auth/fakes.py` under pytest or mypy).
- 2026-11-02 (#42 review round 1):
  - `Listener(state)` takes the expected state; a request without exactly one constant-time-matching
    `state` gets the fixed 404 and listening continues — only a matching request ends it (a stray or
    forged request cannot consume the login).
  - After the token exchange the granted `scope` MUST equal the requested set (granular consent can
    untick boxes); otherwise revoke best-effort and raise `AuthError("scope_mismatch", detail=…)` naming
    missing/unrequested scopes (only well-formed Google scope names are echoed); nothing is stored.
  - Invariant: mail is always enabled for Google, so a Gmail scope is always requested — the profile
    address (and `--expect`) depends on it; `request_scopes` raises `ConfigError` otherwise.
  - `build_auth_url(..., login_hint=None)`: `--expect` is sent as `login_hint`; the exact
    (case-insensitive) match against the profile address is still enforced.
  - `logout` revokes first, then deletes; a failed revoke still deletes and the CLI prints the
    permissions URL.
  - Refresh: after refreshing, the entry is re-read; if another process stored a newer entry
    meanwhile (different refresh token or later expiry) it is kept and the fresh access token is only
    returned, not written. The lock stays per event loop (cross-process: last-writer-newer wins).
  - The CLI saves/restores the terminal mode of `/dev/tty` (fallback: stdin) around login.
- 2026-11-07 (#58, ADR-20261107-mail-move): Google `status` warns that `HOOT_ALLOW_MAIL_MOVE` has no effect
  (`mail.move` has no Google scopes and is never enabled for Google; request scopes unchanged).
- 2026-11-07 (#60, ADR-20261107-mail-move Amendments): superseded. `request_scopes` returns `gmail.modify` (not
  `gmail.readonly`) when `mail.mark` and/or `mail.move` is enabled. Refresh sends no scopes, so a missing grant
  only means the write tool is not registered. `status` warns, per enabled write tool (`mark_read`,
  `move_messages`), that `gmail.modify` is not granted (with the login command); warns when
  `HOOT_ALLOW_MAIL_MOVE` is set with an empty `HOOT_MAIL_MOVE_FOLDERS`; `MODIFY_WARNING` names both tools/flags;
  the over-scope check accepts `gmail.modify` with move only.

## Exceptions
- Deviations require an ADR update approved by the owner.
