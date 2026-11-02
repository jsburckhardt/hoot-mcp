# ADR-20261102-google-oauth: Google sign-in via loopback + PKCE on httpx2, tokens in keyring

- **Status:** Accepted
- **Date:** 2026-11-02
- **Work item:** docs/work/20261102-gmail (issue #42)
- **Supersedes:** — (extends ADR-20261026-auth-token-storage and ADR-20261028-multi-account to a second provider)

## Context
Google's device flow supports only `openid`/`email`/`profile`, two Drive and two YouTube scopes — no Gmail or
Calendar scope ([limited-input-device, *Allowed scopes*](https://developers.google.com/identity/protocols/oauth2/limited-input-device#allowedscopes)).
Installed apps must use the authorization-code flow with a loopback redirect and PKCE
([native-app](https://developers.google.com/identity/protocols/oauth2/native-app)); the manual copy/paste (OOB)
redirect is deprecated and no longer supported. hoot often runs on a headless host. Desktop-app clients get a
client secret that Google states is **not confidential** ("Desktop apps are public clients and cannot keep
secrets confidential"). Measured dependency cost (uv, Python 3.12, throwaway container, 2026-11-02):

| Option | Packages added to hoot's 43 | Notes |
|---|---|---|
| Own OAuth2 PKCE client on httpx2 + stdlib | **0** | ~250 LOC; async; `MockTransport` tests |
| `google-auth` 2.62.0 + `google-auth-oauthlib` 1.5.0 (+`requests`, already via msal) | **+6** (google-auth, google-auth-oauthlib, oauthlib, requests-oauthlib, pyasn1, pyasn1-modules) → 49 | Sync `requests`; `run_local_server` binds `localhost`, no paste path |
| `google-api-python-client` 2.201.0 (+oauthlib) | **+12** (+15) | httplib2, protobuf, proto-plus, google-api-core, discovery docs |

## Decision
We will:
- **Not add any dependency.** Implement a minimal OAuth 2.0 authorization-code + PKCE client in
  `src/hoot/google/oauth.py` on `httpx2` and stdlib (`secrets`, `hashlib`, `base64`, `http.server`, `getpass`).
  `google-auth*` and `google-api-python-client` are rejected (table above).
- **Login (`hoot login`, CLI only — the server never starts an interactive flow):**
  1. `state` = `secrets.token_urlsafe(32)`; `code_verifier` = `secrets.token_urlsafe(64)` (86 chars, RFC 7636
     charset); `code_challenge` = base64url(SHA-256(verifier)) without padding; method `S256` only.
  2. Bind a one-shot listener on **`127.0.0.1`, port 0** (ephemeral); `redirect_uri=http://127.0.0.1:<port>/`.
  3. Print (stderr) the authorization URL `https://accounts.google.com/o/oauth2/v2/auth?client_id&redirect_uri&
     response_type=code&scope=<space-joined>&code_challenge&code_challenge_method=S256&state&access_type=offline&
     prompt=consent` (prompt=consent guarantees a refresh token on re-login). The URL contains no secret.
     `--browser` opens it with stdlib `webbrowser`; default prints only (headless hosts, auditability).
  4. Wait for **either** the loopback callback **or** a pasted redirect URL (headless fallback: browser on
     another machine; the page fails to load, the user copies the address bar). Pasted input is read with
     `getpass` (no echo, not in scrollback). Alternatively the user can `ssh -L <port>:127.0.0.1:<port>`.
  5. Callback/paste validation, identical for both paths: URL must parse as `http://127.0.0.1:<our port>/`
     (paste: scheme/host/port/path must equal our `redirect_uri`); query must contain exactly one `state` and
     either one `code` or one `error`; `state` compared with `hmac.compare_digest`; **single use** (first
     valid result wins, listener closed, further input ignored); overall **timeout 300 s** → `login_failed`.
     `error=access_denied` etc. → `login_failed` (error value never echoed). Listener: GET `/` only, other
     paths/methods 404; `Host` header must be `127.0.0.1:<port>`; response is a fixed static page (nothing
     reflected); bound to loopback only; no request logging (`log_message` suppressed).
  6. Exchange: `POST https://oauth2.googleapis.com/token` form `grant_type=authorization_code, code,
     code_verifier, redirect_uri, client_id, client_secret`. Require `refresh_token`, `access_token`,
     `expires_in`, `scope`; else `login_failed`.
  7. Identity for `--expect` and `status`: `GET https://gmail.googleapis.com/gmail/v1/users/me/profile` →
     `emailAddress` (works with `gmail.readonly`/`gmail.modify`; no `openid`/`email` scope, no id_token
     parsing). Mismatch (case-insensitive) → `account_mismatch`, nothing stored, and the fresh grant is
     revoked best-effort.
- **Token storage:** OS keyring only, same allowlisted backends, worker, timeout and fail-closed rules
  (CC-auth). Service `hoot-mcp`; entries keyed by **(provider, client id, account)**:
  `google:«client_id»` (unnamed), `google:«client_id»:«account»`, index `google:«client_id»/index`.
  Microsoft entries are unchanged (`«guid»…`); a GUID never starts with `google:`, so no aliasing. Value:
  JSON `{"v":1,"refresh_token","access_token","expires_at":<epoch s>,"scope":"<space list>","email"}`
  (`email` is the profile address, for `status` only).
- **Refresh:** `get_access_token(config)` returns the cached access token if it expires in >60 s; else
  `POST /token` `grant_type=refresh_token, refresh_token, client_id, client_secret` under the per-loop
  `asyncio.Lock` (same serialisation as MSAL). Write-back only if the entry still exists (multi-account rule).
  A new `refresh_token` in the response replaces the old one. `invalid_grant` → `auth_required` with the hint
  "Google refresh token expired or revoked (Testing apps expire after 7 days)". Granted scopes come from the
  stored `scope` string (updated from each token response); tokens are never decoded.
- **Logout:** delete the entry + index row, then **best-effort revoke** `POST https://oauth2.googleapis.com/revoke`
  (form `token=<refresh_token>`); revocation failure is reported but the local entry is still removed. Print
  https://myaccount.google.com/permissions for manual revocation.
- **Client secret:** `HOOT_GOOGLE_CLIENT_SECRET` env var in the MCP client config next to the client id. It is
  not a security boundary (Google: public client), but it is still never logged, printed, put in errors or
  `repr` and is added to the redaction filter. Not stored in the keyring (it is configuration, not a credential
  of the user; keeping it in env keeps `hoot serve` start-up identical to Microsoft).
- **Auth HTTP:** the OAuth module has its own `httpx2.AsyncClient` (run via `asyncio.run` in the CLI) with a
  transport guard: only `POST https://oauth2.googleapis.com/token` (form keys ⊆ the two grant shapes),
  `POST https://oauth2.googleapis.com/revoke` (`token` only) and `GET …/gmail/v1/users/me/profile`.
  `accounts.google.com` is only ever opened by the user's browser.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Device flow | Same UX as Microsoft | Gmail/Calendar scopes not allowed | Impossible |
| `google-auth-oauthlib` `InstalledAppFlow` | Official, maintained | +6 pkgs; sync `requests` second HTTP stack; `localhost` bind; no paste fallback; refresh needs `google.auth.transport.requests` | Cost > ~250 LOC we can audit and mock |
| `google-api-python-client` | Full typed-ish surface | +12/+15 pkgs, discovery docs, httplib2, protobuf | Same reasoning as msgraph-sdk |
| OOB copy/paste redirect | Simplest headless UX | Deprecated, no longer supported | Impossible |
| `openid email` + id_token for `--expect` | Standard identity | Extra scopes; JWT parsing/validation | Gmail profile gives the address with existing scope |
| Client secret in keyring | Not in MCP config | Extra setup step; it is not confidential | Env is enough; still redacted |
| Bind `localhost` / `[::1]` | Works where IPv4 loopback absent | `localhost` may resolve off-loopback | `127.0.0.1` is explicit |

## Consequences
- Positive: 0 new packages; one HTTP library; every Google request is in code we own and guard.
- Negative / trade-offs: we own a security-relevant OAuth implementation (high review tier; RFC 7636/8252 tests).
  Google apps in **Testing** need `hoot login` every 7 days (see ADR-20261102-google-provider, publishing status).
  Two concurrent processes can still lose a refresh write-back (as with MSAL).
- Follow-ups: live check that an In-production unverified app's refresh token outlives 7 days (Verify stage).

## Related
- Core-components: CC-google-auth, CC-auth, CC-config, CC-cli, CC-logging
- ADRs: ADR-20261102-google-provider, ADR-20261026-auth-token-storage, ADR-20261028-multi-account, ADR-20261026-runtime-stack

## Amendments
- 2026-11-02 (#42 implementation): `hoot logout --provider google` reports removal and revocation separately
  (`hoot.auth.logout_detail`); `AuthError` carries `provider` and a fixed `hint` key so messages name
  `hoot login --provider google` and the Testing-mode 7-day expiry. Status Accepted with the implementation PR.
