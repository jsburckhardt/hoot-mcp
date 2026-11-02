Status: done

# #42 Review round 1 — findings → resolutions

Branch `feat/42-gmail` (v0.4.0). Two review slices: **AUTH** (CC-google-auth, ADR-20261102-google-oauth)
and **CLIENT/DOCS** (CC-google-client, README, CHANGELOG). All findings applied in one commit
(`fix(google): address review round 1`); `just verify` green.

## Slice AUTH

| # | Finding | Resolution |
|---|---------|------------|
| 1 | Loopback listener accepted the first well-formed `GET /?…` regardless of `state`; a stray/forged request consumed the single-use listener and killed the login. | `Listener(state)`: the handler requires exactly one `state` equal (`hmac.compare_digest`) to the expected value; anything else gets the fixed 404 and listening continues. Only a matching request ends it. Tests: missing/wrong/empty/duplicate/prefix state rejected without consuming; `test_stray_request_does_not_consume_listener`; login-level `test_forged_state_then_real_redirect_wins`. |
| 2 | Is mail always enabled for Google? The `--expect` / address check relies on the Gmail profile. | Confirmed: `enabled_capabilities` always contains `mail.read`, so a Gmail scope is always requested. Documented as an invariant in `request_scopes` and CC-google-auth; `request_scopes` now raises `ConfigError` if a configuration ever lacks a Gmail scope. Test `test_gmail_scope_invariant`. |
| 3 | Granted scopes were not checked after the token exchange (granular consent lets users untick boxes). | `scope_mismatch(requested, granted)`: granted must equal the requested set. Otherwise the fresh grant is revoked best-effort, nothing is stored, and `AuthError("scope_mismatch")` names missing and unrequested scopes (only well-formed Google scope names are echoed; others are counted). Checked before the profile call. Tests: missing calendar, missing Gmail, extra `gmail.modify`, unrecognised extra; helper test. |
| 4 | TTY restore only saved stdin's mode, but `getpass` turns echo off on `/dev/tty`. | `_tty_restored` opens `/dev/tty` (`O_NOCTTY`), saves/restores its termios mode and closes it; falls back to stdin, no-op without a terminal or `termios`. Tests with a pty and with no terminal. |
| 5 | `--expect` was not passed to Google. | `build_auth_url(..., login_hint=…)`: `--expect` (stripped) is sent as `login_hint`. README documents that it only pre-selects the account; the exact (case-insensitive) match against the profile address is still enforced. Tests for presence/absence. |
| 6 | Logout deleted the entry before revoking. | Revoke first, then delete; a failed revoke still deletes and the CLI prints "revoke hoot's access at https://myaccount.google.com/permissions". Tests `test_logout_revokes_before_deleting`, updated CLI message test. |
| 7 | Redaction missed `4/` codes not starting `4/0` and URL-encoded `4%2F…` / `1%2F%2F…` forms. | Patterns now cover `4/` and `4%2F` (case-insensitive, ≥8 token chars so dates like `4/12` stay) and `1//` / `1%2F%2F`. Tests for each form plus plain-text non-matches. |
| 10 | Refresh race across processes (the lock is per event loop): an older refresh could overwrite a newer entry. | After refreshing, the entry is re-read: gone → `auth_required` (no resurrection, as before); changed and newer (different refresh token or later/equal expiry) → kept untouched and the fresh access token is just returned; unchanged → written back. Documented in CC-google-auth. Tests `test_newer_entry_written_during_refresh_is_kept`, `test_unchanged_entry_is_written_back_after_refresh`. |
| 11 | Optional item. | Skipped (optional; not needed for this release). |

## Slice CLIENT/DOCS

| # | Finding | Resolution |
|---|---------|------------|
| 1 | CHANGELOG: the old Unreleased `mark_read` Security and schema Fixed entries shipped in v0.3.0 but sat under 0.4.0 (two Security sections). | Moved into `[0.3.0]`; `[0.4.0]` has a single Security section (now also listing the review-round hardening); `[Unreleased]` is empty. |
| 2 | `search_messages` says "not spam/trash" but `q` operators reach them. | Tool description and README "Differences from Outlook" now say spam/trash are excluded by default but `in:spam`, `in:trash`, `in:anywhere` do reach them (read-only). |
| 3 | No response size cap in the Google or Graph client. | `hoot.graph.limits.CappedTransport` wraps the transport of both clients: declared Content-Length > 10 MiB is refused before reading; otherwise the body stream raises once >10 MiB arrived. Both clients map it to `graph_error` (WARNING log, no body). A transport wrapper keeps the AST guard on `_http` verbs (`get`/`post`/`patch` only). Tests in both client suites (declared and chunked bodies). |
| 4 | `list_folders` ran per-label lookups each with its own deadline; one vanished label failed the whole call. | `GoogleClient.get_labels(ids)` runs all lookups under one overall deadline and returns per-label errors; `list_folders` skips `not_found` and raises anything else. Tests in client and tool suites. |
| 5 | `gcal` ran `html_to_text` on unbounded descriptions. | Raw description truncated to `MAX_RAW_DESCRIPTION` (8 × `BODY_LIMIT`) characters first. Test. |
| 6 | README Hermes example put the client secret inline; serve-time warning undocumented. | Note under the Hermes example: values are literal, keep `config.yaml` private (`chmod 600`), use `${HOOT_GOOGLE_CLIENT_SECRET}` in clients that expand variables (Copilot example already does). Documented that `hoot serve` logs the `gmail.modify` send warning when `mark_read` is registered. |

## Docs touched
CC-google-auth and CC-google-client Amendments, README (login, logout, consent, Hermes, differences),
CHANGELOG, `llms.txt` (graph package now includes the shared size cap).

## Round 2
1 major: exact granted-scope equality could lock users out and revoke all grants when Google merges previously granted scopes (e.g. `gmail.modify` from an earlier mark-enabled login) or identity scopes (`openid`, `userinfo.*`) into the token response. Fixed by orchestrator: `classify_granted` refuses (revoke, store nothing) only on missing requested scopes or unknown extras; identity scopes are dropped; known hoot Google scopes are kept and surface via `hoot status` over-scope warning while registry/write guard keep gating writes. Tests added. Minor accepted: OAuth token/revoke client response size uncapped (fixed small Google endpoints).
