# ADR-20261026-auth-token-storage: Bring-your-own app, device code flow, tokens in OS keyring

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
Personal Microsoft accounts (Outlook.com) authenticate via the `consumers` authority. hoot runs headless (no browser) on the Hermes host. Tokens grant mailbox access and must never touch plain files. The Hermes host has `gnome-keyring-daemon` on the user D-Bus session; bare containers have no backend (`keyring.backends.fail.Keyring`).

## Decision
We will:
- Require a **user-registered Azure app** (Supported account types: *Personal Microsoft accounts only*; *Allow public client flows*: Yes). Its client ID comes from config (`HOOT_CLIENT_ID`), never hard-coded. No client secret exists.
- Use MSAL `PublicClientApplication` with authority `https://login.microsoftonline.com/consumers` and the **device code flow** (`hoot login`) — user enters the code at microsoft.com/link.
- Persist the MSAL token cache **only** in the OS keyring (service `hoot-mcp`, entry keyed by client ID), serialised on change. If no secure backend is available (fail/null/plaintext backends), hoot **fails closed** with an actionable error — no file fallback.
- Acquire tokens with `acquire_token_silent` (silent refresh); if it fails, tools return a fixed "run `hoot login`" error. The server never starts an interactive flow.
- MSAL is synchronous: token acquisition runs via `asyncio.to_thread`, serialised by a single lock so concurrent tool calls never refresh twice or race cache writes.
- **Granted scopes** are read from the MSAL token result `scope` field (or the cache AccessToken entry) — personal-account access tokens are opaque and are never decoded.
- Keyring access has a timeout (default 5 s); a locked/unreachable keyring yields `auth_required`, never a hang. The MCP client must pass `DBUS_SESSION_BUS_ADDRESS` to hoot on Linux. Supported platforms for v1: Linux (Secret Service) and macOS (Keychain). Windows is unsupported until the cache fits Credential Manager's ~2.5 KB limit (chunking would need an ADR update).
- MSAL `enable_pii_log` stays `False`.
- `hoot logout` removes the keyring entry (this does not revoke consent; revoke at https://account.live.com/consent/Manage); `hoot status` shows account username, granted scopes and expiry — never token material.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Interactive browser flow | Familiar | Needs browser/redirect on host | Headless host |
| msal-extensions encrypted file | Cross-platform | Extra dep; file on disk | Keyring is sufficient |
| Plain JSON cache file | Simple | Readable by any process as user | Violates no-plaintext rule |
| Shared/published client ID | Zero setup | Trust in a third party app | BYO is auditable |

## Consequences
- Positive: No secrets in repo/config; owner controls the app and can revoke it.
- Negative / trade-offs: Setup requires Azure app registration; headless servers need a keyring daemon.
- Follow-ups: README: app registration and keyring setup (#11).

## Related
- Core-components: CC-auth, CC-config, CC-cli
- ADRs: ADR-20261026-scope-capability-model
