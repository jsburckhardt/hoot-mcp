Status: done

# Review — #6 (round 1)

| # | Finding | Resolution |
|---|---|---|
| 1 | BLOCKER: keyring "secure" check was a denylist + priority heuristic | `store.ALLOWED_BACKENDS` exact-class allowlist (SecretService, libsecret, macOS); plain `ChainerBackend` only if non-empty and all members allowlisted. Tests: unknown backend priority 99, subclass, Windows, `PYTHON_KEYRING_BACKEND` override, chainer mixes. ADR amendment. |
| 2 | BLOCKER: timed-out keyring thread kept running; a stale write could land later | One module-level busy `threading.Lock` held until the daemon worker really finishes; new calls while busy fail fast with `keyring_unavailable`. Tests: hang then second call fails fast (<0.2 s, no write); hanging `keyring.get_keyring`. |
| 3 | Keyring failures reported as `auth_required` (misleading) | New code `keyring_unavailable` ("OS keyring is locked or unreachable; unlock it and retry.") for timeouts, busy, errors, incl. save after a successful login (tested). |
| 4 | Login merged into old cache; `accounts[0]` picked arbitrarily | `login` starts from an empty cache (new login replaces old); `_select_account` everywhere: ≠1 account → `auth_required`. |
| 5 | Granted scopes/expiry merged across all AccessToken entries | Filtered by the account's `home_account_id`/`environment`/`realm`; newest entry (`cached_at`) only. Tested with old/new entries and an orphan account's token. |
| 6 | Silent error mapping too coarse | `invalid_grant`/`interaction_required`/`consent_required`/`None`/no account → `auth_required`; other error dicts, non-dict results and exceptions → `auth_failed`. |
| 7 | Lock is in-process only | Documented in CC-auth Rules (no cross-process file lock; re-run `hoot login` on lost write). |
| 8 | CLI could leak exception text | Final `except Exception` → `hoot: unexpected error`, exit 1; tested. |
| 9 | Keyring thread leak | Covered by 2. |
| 10 | Empty request scopes | `request_scopes` raises `ConfigError` before the device flow (tested). |
| 11 | No test against real MSAL | Real `msal.PublicClientApplication` with stub `http_client` (openid-configuration, instance discovery, devicecode, token endpoints): reserved-scope `ValueError`, device flow login, silent from cache, refresh write-back, `invalid_grant` → `auth_required`, multiple accounts, status/granted scopes from real cache; unhandled requests fail the test; sockets blocked. |
| 12 | Docs | CC-auth Interfaces/Rules/Testing, CC-cli errors, ADR Amendments. |

## Round 2
| # | Finding | Resolution |
|---|---|---|
| R2-1 | ADR Decision promised cross-call serialisation beyond what code does | ADR amendment: per-process lock, cross-process limitation documented |
