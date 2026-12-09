# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.0] - 2026-12-09

First release intended for PyPI (`hoot-mcp`), prepared for making the repository public (#45).

### Added
- `scripts/install.sh [tag] [prefix]`: install a tagged release on Linux/macOS without sudo — checksum-verified
  assets, hash-enforced dependencies, one prefix per version (#44). `just shellcheck` (in `just verify`) lints it.
- Weekly security scan (#46): `.github/workflows/security.yml` runs `just security` (pip-audit, ruff `S`,
  gitleaks over git history, zizmor) and opens/updates one "Weekly security scan findings" issue on failure.
  Dev deps `pip-audit` and `zizmor`; `gitleaks` (sha256-pinned) in the devcontainer.
- `PRIVACY.md`: privacy policy (self-hosted, no data collected by the author, no telemetry, Google API Services
  User Data Policy / Limited Use, how to revoke); used as the Google OAuth app's privacy-policy URL (#45).
- Release: build provenance attestations for sdist and wheel (`actions/attest-build-provenance`), verified by
  `publish-pypi` with `gh attestation verify` before upload; `publish-pypi` runs in the `pypi` environment
  (owner as required reviewer). Both take effect once the repo is public (#45).

### Changed
- `hoot status`: the "Granted scopes exceed enabled capabilities" warning now says that `HOOT_ALLOW_*` flags
  set only in the MCP client config must also be set in the shell running `hoot status` (#45).

### Fixed
- `hoot logout` for the unnamed account printed `(account (default))`; now `(default account)` (#45).

### Security
- Dependency fixes: `httpx2` 2.18.0; `opentelemetry-api` 1.46.1 (CVE-2026-126360).
- Devcontainer features locked by `.devcontainer/devcontainer-lock.json` (version + sha256 integrity);
  Dependabot `devcontainers` ecosystem proposes bumps (#45).

### Docs
- README "Why": why hoot exists and the name; one server per account; note that Microsoft's consent screen
  shows your own app as "unverified" (#43).
- README: Microsoft message ids containing `/` can be read but not marked or moved (#45).

## [0.6.0] - 2026-11-07

### Added
- Microsoft: opt-in `move_messages(ids, folder)` (#58, ADR-20261107-mail-move). Enabled per account by
  `HOOT_ALLOW_MAIL_MOVE=true` plus a non-empty `HOOT_MAIL_MOVE_FOLDERS` (comma-separated top-level folder
  names, max 10, strictly validated, never echoed) and `Mail.ReadWrite` consent (same grant as
  `mark_read`; re-run `hoot login` with both set). Moves up to 50 messages into a configured folder only
  (matched ignoring case, resolved by name at call time, never created); returns per-id status and the
  new message id, never content.
- Gmail: the same opt-in `move_messages` (#60, ADR-20261107-mail-move Amendments). `HOOT_ALLOW_MAIL_MOVE=true` +
  `HOOT_MAIL_MOVE_FOLDERS` (Gmail **user-label** names) + `gmail.modify` (the `mark_read` grant; re-login with
  `--provider google` only if not granted yet). A move adds the configured label and removes `INBOX` in one
  request; ids do not change (`new_id` = id). Labels are resolved by name at call time (exactly one user label,
  ignoring ASCII case; labels with non-ASCII/invalid names are ignored), never created; system labels (Inbox,
  Spam, Trash, …) are never targets. Only the given message changes: a thread whose other messages keep
  `INBOX` stays in the Inbox. The modify request is idempotent and retried (≤3) only on 429/503/rate-limit
  403 **with** `Retry-After`; the label lookup is bounded by the client deadline, not the 60 s move budget.

### Security
- Graph write guard additionally allows exactly `POST /v1.0/me/messages/{id}/move` with body
  `{"destinationId": <id>}` (no query, no other keys); JSON bodies with duplicate keys are now rejected
  for both writes. The move is retried only on 429 with `Retry-After` (not idempotent).
- Google write guard additionally allows exactly `POST …/messages/{hex}/modify` with body
  `{"addLabelIds":[<id>],"removeLabelIds":["INBOX"]}` where `<id>` matches `Label_[0-9]+`, is not a system id and
  is the **current** id the client resolved for a configured name in this process (a re-resolve replaces the old
  id; never tool input). `hoot login --provider google` and `hoot serve`
  warn that `gmail.modify` can send mail whenever mark or move is enabled.

## [0.5.0] - 2026-11-03

### Added
- Google: read configured non-primary calendars (#55). `HOOT_GOOGLE_CALENDARS` (default `primary`) takes up
  to 10 comma-separated `id` or `alias=id` entries (strict id/alias validation, never echoed). `list_events` /
  `search_events` query all configured calendars concurrently under one deadline and merge by start; new
  optional `calendar` input (alias or id) restricts to one; each event and `get_event` output carries
  `calendar` (alias, else id); only `not_found` / `forbidden` calendars are listed in `calendar_errors`
  (auth, timeout, throttling and other errors fail the call; if every calendar fails, the first error is
  raised). Events in several configured calendars are de-duplicated (iCalUID + start, or id), keeping
  the first configured calendar's label. `search_events` `scanned_until` is an inclusive boundary
  (continue from it; null if a capped calendar had no readable start); `scanned` counts inspected
  matches. The alias `primary` is rejected. `get_event` takes an optional `calendar`
  (default `primary` if configured, else the first). No new scope. Microsoft tools and schemas unchanged;
  the variable is ignored (warning) for Microsoft.

### Security
- Google write guard: calendar GETs are allowed only for the configured calendar ids; the single path
  segment must be the id's canonical once-percent-encoded form (double encoding, `%2F`, lowercase or
  needless escapes and unconfigured ids are rejected). Still no non-GET calendar request.

## [0.4.1] - 2026-11-02

### Fixed
- Microsoft accounts: granted scopes were read only from unexpired cached access tokens (MSAL hides expired ones), so about an hour after sign-in `mark_read` was not registered, `hoot status` showed no scopes and silent refresh dropped `Mail.ReadWrite` (#48).

## [0.4.0] - 2026-11-02

### Added
- Google provider (#42): `HOOT_PROVIDER=google` serves a Gmail + Google Calendar account with the same 7 read
  tools and the opt-in `mark_read` (same names and output models). Config `HOOT_GOOGLE_CLIENT_ID` /
  `HOOT_GOOGLE_CLIENT_SECRET` (own Desktop-app OAuth client); scopes `gmail.readonly` +
  `calendar.events.readonly`, `gmail.modify` instead of `gmail.readonly` with `HOOT_ALLOW_MAIL_MARK`
  ([ADR-20261102-google-provider](docs/architecture/adrs/ADR-20261102-google-provider.md)).
- `hoot login|status|logout --provider google`: loopback (`127.0.0.1`) + PKCE sign-in with a hidden paste
  fallback for headless hosts, `--browser`, `--expect`; tokens in the OS keyring under a Google-only entry;
  `logout` also revokes the grant ([ADR-20261102-google-oauth](docs/architecture/adrs/ADR-20261102-google-oauth.md)).
- `GoogleClient`: typed Gmail/Calendar GETs plus one modify POST, strict id validation, `pageToken` paging,
  bounded retries (429/503/rate-limit 403 with `Retry-After`).
- README "Google (Gmail + Calendar) setup" (Cloud console, publishing status, headless login, MCP client
  examples, differences from Outlook, troubleshooting); Google fixtures and an end-to-end Google test.

### Security
- Google transport write guard: only GETs to the Gmail `users/me` and primary-calendar events prefixes, and
  `POST …/messages/{hex id}/modify` with exactly `{"removeLabelIds":["UNREAD"]}` / `{"addLabelIds":["UNREAD"]}`.
- `gmail.modify` can send mail; `hoot login` warns when `HOOT_ALLOW_MAIL_MARK` is set for Google, and
  `hoot serve` logs the same warning when `mark_read` is registered.
- Google login: the loopback listener only accepts a redirect with exactly one matching `state` (anything
  else gets 404 and does not end the login); the granted scopes must equal the requested ones (an unticked
  granular-consent box revokes the grant and stores nothing, naming the missing scopes); `--expect` is sent
  as `login_hint`; `logout` revokes before deleting the keyring entry.
- Response bodies (Graph and Google) are streamed and capped at 10 MiB (`graph_error` beyond); Google
  refresh tokens and authorization codes are also redacted in their URL-encoded forms.
- No new dependencies (Google over `httpx2`).

## [0.3.0] - 2026-10-29

### Security
- `mark_read` hardening (#40 review): a write guard in the Graph client transport rejects every non-GET request
  except `PATCH /me/messages/{id}` with body exactly `{"isRead": bool}` before sending; write-path ids must match
  `[A-Za-z0-9_\-=+]` (no `/`); one 60 s deadline per call (leftovers `error`/`timeout`); INFO log of the changed
  count; WARNING when the flag and consent are present but scopes exceed the enabled capabilities.

### Fixed
- Published MCP input schemas now carry the models' constraints and descriptions (e.g. `mark_read.ids`
  `minItems: 1`, `maxItems: 50`, `uniqueItems: true`); previously only the bare type was published.

### Added
- Opt-in `mark_read(ids, read=true)` tool: marks 1–50 messages read/unread, per-id `ok`/`not_found`/`error`,
  no message content. Enabled per account with `HOOT_ALLOW_MAIL_MARK=true` **and** `Mail.ReadWrite` consent
  ([ADR-20261029-mail-mark](docs/architecture/adrs/ADR-20261029-mail-mark.md)).
- `GraphClient.set_message_read`: the only non-GET request (`PATCH /me/messages/{id}`, body `{"isRead": bool}`).
- `hoot status` warns when `HOOT_ALLOW_MAIL_MARK` is set but `Mail.ReadWrite` is not granted.
- MCP tool annotations for write tools.

### Changed
- With `HOOT_ALLOW_MAIL_MARK=true`, `hoot login` requests `Mail.ReadWrite` instead of `Mail.Read`.
  Without it, requested scopes are unchanged.

### Migration
- No action needed for read-only use. To enable marking: set the flag in that account's MCP server `env`,
  run `HOOT_ALLOW_MAIL_MARK=true hoot login --account NAME`, add `mark_read` to the client's tool allowlist.

## [0.2.0] - 2026-10-28

### Added
- Named accounts: `hoot login|status|logout --account NAME`; one keyring entry per account
  (`«client_id»:«account»`) plus a non-secret account index (`«client_id»/index`).
- `HOOT_ACCOUNT` binds `hoot serve` to exactly one account (no fallback; `auth_required` names the account).
- `hoot login --expect ADDRESS` refuses, storing nothing, if a different account signs in.
- `hoot status` without `--account` lists every known account and its signed-in address.

### Changed
- `auth_required` tool errors of a bound server name the account (`hoot login --account NAME`).

### Migration
- No action needed: without `--account`/`HOOT_ACCOUNT` the v0.1 keyring entry is used as before.
  To name it: `hoot login --account NAME`, then `hoot logout` (removes the unnamed entry), then set `HOOT_ACCOUNT`.

## [0.1.0] - 2026-10-27

### Added
- stdio MCP server (`hoot serve`) for a personal Microsoft account via Microsoft Graph.
- Device-code login (`hoot login`, `hoot status`, `hoot logout`) with MSAL; tokens stored only in the OS keyring.
- Read-only mail and calendar tools with typed pydantic inputs/outputs and typed OData queries (no raw passthrough).
- Opt-in write capabilities: registered only when `HOOT_ALLOW_<CAP>=true` **and** the scope is consented.
- Sanitiser: mail/calendar content returned inside an untrusted-content envelope.
- Release pipeline: tagged builds attach sdist, wheel, hash-pinned `requirements.lock` and `SHA256SUMS`
  to a GitHub Release; PyPI publishing via trusted publishing (OIDC), triggered manually by the owner.

### Security
- Least-privilege Graph scopes; read-only by default.
- No secrets, tokens or mail content in logs or errors (redaction filter, quiet HTTP loggers).
- No telemetry: no OpenTelemetry SDK or exporter is installed (guarded by a test).
- Python dependencies pinned in `uv.lock` (hash-pinned `requirements.lock` for releases) and CI actions pinned by
  full commit SHA. Not fully pinned yet: devcontainer features use major-version tags (e.g. `:1`, `:2`) and the
  base image is not digest-pinned; follow-up to pin them by digest.

[Unreleased]: https://github.com/jsburckhardt/hoot-mcp/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/jsburckhardt/hoot-mcp/releases/tag/v0.1.0
