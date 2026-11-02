Status: done

# #42 Gmail + Google Calendar — plan

Research: [research.md](research.md). Decisions: [ADR-20261102-google-provider](../../architecture/adrs/ADR-20261102-google-provider.md),
[ADR-20261102-google-oauth](../../architecture/adrs/ADR-20261102-google-oauth.md); components
[CC-google-auth](../../architecture/core-components/CC-google-auth.md), [CC-google-client](../../architecture/core-components/CC-google-client.md).
This PR is docs only (research/plan/ADRs/CCs/threat model). Implementation is a follow-up PR on the same issue,
risk tier **high** (new modules, auth, scopes, a write verb).

## Owner decisions
| # | Decision | Recommendation | Default if no answer |
|---|---|---|---|
| D1 | Google OAuth app publishing status | **External + In production, unverified (personal use)**: one click-through of the unverified-app warning; ≤100 users ever; Google ties the 7-day refresh expiry to *Testing* only (research §4, to be confirmed live, AC-12). Testing = weekly `hoot login`. Full verification (verified-domain homepage, privacy policy, demo video, **annual CASA assessment** by a paid third-party assessor) is Google vetting apps for distribution, not extra security for one owner → not pursued | README documents both; recommends (b) |
| D2 | `hoot logout` revokes the Google grant | Yes, best-effort (`/revoke`), local entry removed regardless | Yes |
| D3 | `calendar.events.readonly` (primary calendar only) instead of `calendar.readonly` | Yes (narrower) | Yes |
| D4 | `hoot-mcp[google]` extra | No — 0 new packages | No |
| D5 | `gmail.modify` can send mail: still offer `mark_read` on Google? | Yes, opt-in + guard + louder warning | Yes |

## Acceptance criteria
| AC | Deliverable | Evidence (implementation PR) |
|---|---|---|
| AC-1 | `HOOT_PROVIDER` (`microsoft` default, `google`), `HOOT_GOOGLE_CLIENT_ID`/`_SECRET` strict validation, secret never in repr/errors/logs; Microsoft config unchanged | tests/test_config.py (`test_provider_*`, `test_google_*`), tests/test_logging.py (secret redaction) |
| AC-2 | Google scopes: read-only = `gmail.readonly` + `calendar.events.readonly`; mark flag → `gmail.modify` instead of `gmail.readonly`; over-scope disables writes | tests/test_config.py, tests/tools/test_registry.py |
| AC-3 | Login: PKCE S256 + state; 127.0.0.1 ephemeral listener; paste fallback; state mismatch / wrong host/port/path / duplicate params / replay / `error=` / timeout → `login_failed`; nothing stored on failure | tests/google/auth/test_oauth.py, test_loopback.py |
| AC-4 | Token stored only in keyring entry `google:«client_id»[:«account»]` (+ index); no alias with Microsoft entries; refresh with lock, rotation, write-back only if entry exists; `invalid_grant` → `auth_required` + 7-day hint | tests/auth/test_store.py, tests/google/auth/test_refresh.py |
| AC-5 | `--expect` via Gmail profile; mismatch stores nothing + revokes; `logout` deletes + revokes best-effort; `status` shows address, scopes, expiry | tests/google/auth/test_oauth.py, tests/test_cli.py |
| AC-6 | `GoogleClient` typed methods; only allowed hosts/prefixes; pageToken paging with caps; error mapping; retries | tests/google/client/test_client.py |
| AC-7 | Google write guard: only the exact modify POST bodies; everything else rejected before sending; AST rule extended | tests/google/client/test_guard.py, tests/tools/test_mail_mark.py (smoke) |
| AC-8 | Strict id validation (message hex, label, event, page token) before any request and on output metadata | tests/google/client/test_validation.py, tests/tools/test_gmail.py |
| AC-9 | Same tool names and output models on Google; content only in Envelope; differences as in the ADR (has_attachments null in lists, include_children inert, archive/outbox/scheduled `invalid_input`, Google search semantics) | tests/tools/test_gmail.py, test_gcal.py, test_schema_contract.py |
| AC-10 | `mark_read` on Google: flag + `gmail.modify` granted; exact bodies; 50-id cap; statuses | tests/tools/test_gmail_mark.py |
| AC-11 | Fixtures for labels/messages(list, metadata, full MIME)/profile/events, scrubbed; recorder + guard know Google shapes/hosts; Gmail hex ids faked | tests/fixtures/google/**, tests/test_record_fixture.py |
| AC-12 | Live (owner, devcontainer): login loopback + paste, list/get/search mail, events, mark_read; refresh token of an In-production unverified app still works after >7 days (D1 claim) | verify.md (no data recorded) |
| AC-13 | Docs: README "Google setup", Hermes config example, publishing-status section; overview diagrams (Google login, provider dispatch); threat model T12–T15 final; llms.txt/AGENTS layout/CC owned paths; CHANGELOG 0.4.0; ADRs → Accepted | tests/test_llms_txt.py, render check |

## Tasks
1. (this PR) Research, ADRs, CCs, threat-model rows, indexes. ✔
2. Config + CLI + auth dispatch + Google OAuth (Agent A).
3. Google client + guard + validation (Agent B).
4. Google tools + registry/deps + fixtures/recorder (Agent C).
5. Lead: integrate, docs (README, overview, AGENTS, llms.txt, CHANGELOG, version), `just verify`, review ≤2 rounds.
6. Owner: live test (AC-12), D1 confirmation.

## PARALLELISM MAP (implementation PR)
One wave of three agents with **disjoint write scopes**, then a lead integration step. Interfaces below are
frozen; each agent codes against them with fakes, not against the others' code.

| Agent | Writes (exclusive) | Reads only |
|---|---|---|
| **A — auth/config/CLI** | `src/hoot/config.py`, `src/hoot/auth/**`, `src/hoot/google/oauth.py`, `src/hoot/google/loopback.py`, `src/hoot/cli.py`, `src/hoot/logging.py` (redaction pattern only), `tests/test_config.py`, `tests/auth/**`, `tests/google/auth/**`, `tests/test_cli.py`, `tests/test_logging.py` | ADRs/CCs |
| **B — Google HTTP client** | `src/hoot/google/__init__.py`, `src/hoot/google/client.py`, `src/hoot/google/validation.py`, `tests/google/client/**`, `tests/google/__init__.py`/`conftest.py` if needed | `src/hoot/graph/errors.py`, `src/hoot/graph/validation.py` (import `GraphError`, `search_term`, `WriteGuardError`) |
| **C — tools/registry/fixtures** | `src/hoot/tools/**` (new `gmail.py`, `gmail_mark.py`, `gcal.py`; edit `registry.py`, `deps.py`, `base.py` if needed), `src/hoot/server.py`, `tests/tools/**`, `tests/fixtures/google/**`, `scripts/record_fixture.py`, `tests/test_record_fixture.py` (incl. the AST HTTP-client rule in `tests/tools/test_mail_mark.py`) | — |
| **Lead** | `README.md`, `CHANGELOG.md`, `pyproject.toml` (version), `uv.lock`, `llms.txt`, `AGENTS.md`, `docs/**` | all |

`src/hoot/google/__init__.py` belongs to B and exports only `GoogleClient`; A's modules are imported as
`hoot.google.oauth` (no re-export), so A never edits `__init__.py`.

### Frozen interfaces
**A provides (config):**
```python
# hoot.config
ENV_PROVIDER = "HOOT_PROVIDER"; ENV_GOOGLE_CLIENT_ID = "HOOT_GOOGLE_CLIENT_ID"; ENV_GOOGLE_CLIENT_SECRET = "HOOT_GOOGLE_CLIENT_SECRET"
PROVIDER_MICROSOFT = "microsoft"; PROVIDER_GOOGLE = "google"
GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_MODIFY = "https://www.googleapis.com/auth/gmail.modify"
CALENDAR_EVENTS_READONLY = "https://www.googleapis.com/auth/calendar.events.readonly"
class Config:  # existing frozen dataclass, new fields
    provider: str = "microsoft"
    google_client_id: str | None = None
    google_client_secret: str | None = field(default=None, repr=False)
def capability_scopes(caps, provider: str = "microsoft") -> frozenset[str]
def required_scopes(caps, provider: str = "microsoft") -> frozenset[str]
```
**A provides (auth dispatch; signatures unchanged for Microsoft):**
`hoot.auth.get_access_token(config)`, `granted_scopes(config)`, `status(config)`, `login(...)`, `logout(config)`
dispatch on `config.provider`. `hoot.auth.mail_mark_granted(granted, provider)`.

**B provides:** `hoot.google.GoogleClient` exactly as in CC-google-client (`list_labels`, `get_label`,
`get_profile`, `list_message_ids`, `get_message`, `get_messages_metadata`, `list_events`, `get_event`,
`set_message_unread`, `aclose`), raising `hoot.graph.GraphError` codes; `hoot.google.validation`
(`message_id`, `label_id`, `event_id`, `page_token`, `gmail_query`, `rfc3339`, `before_epoch`).
A uses its own client for profile at login (no dependency on B).

**C provides:** `ToolDeps(graph: GraphClient | None, config: Config, google: GoogleClient | None = None)`;
`make_deps(config)` builds exactly one of them by `config.provider` (token provider = `auth.get_access_token`).
`Capability.factories: Mapping[str, Sequence[Factory]]` keyed by provider; `select_capabilities(config, granted)`
uses `capability_scopes(enabled, config.provider)`. `build_server`/`run_stdio` signatures unchanged.
C tests use a `FakeGoogleClient` implementing B's method list and a fake `Config(provider="google")`.

### Merge order and checks
B and A are independent; C depends only on the frozen signatures. Lead merges A → B → C on one branch,
runs `just verify` in a fresh devcontainer, fixes integration seams (≤1 round per agent), then review.

## Docs to write in the implementation PR (outline)
**README → "Google (Gmail + Calendar) setup"**
1. Google Cloud console → create a project (personal account).
2. *APIs & Services → Library*: enable **Gmail API** and **Google Calendar API**.
3. *Google Auth Platform → Branding/Audience*: User type **External**; add yourself as a test user.
4. *Data access*: add `gmail.readonly` and `calendar.events.readonly` (and `gmail.modify` only if you will use
   `HOOT_ALLOW_MAIL_MARK`).
5. *Clients → Create client → Desktop app*; copy client id and secret (Google: not confidential for desktop
   apps; hoot still never logs it). No redirect URI registration needed (loopback).
6. Publishing status (D1): Testing → re-login every 7 days; **Publish app** (unverified, personal use) →
   click "Advanced → Go to … (unsafe)" once; no verification needed under 100 users; verification only if
   you distribute the app (homepage on verified domain, privacy policy, demo video, annual CASA).
7. `HOOT_PROVIDER=google HOOT_GOOGLE_CLIENT_ID=… HOOT_GOOGLE_CLIENT_SECRET=… hoot login --provider google --account gmail --expect you@gmail.com`
   → open the printed URL; on a headless host either `ssh -L PORT:127.0.0.1:PORT host` or paste the final
   (unloadable) URL from the browser address bar into the prompt.
8. Revoke: `hoot logout --provider google --account gmail` or https://myaccount.google.com/permissions.

**Hermes config example**
```yaml
mcp_servers:
  gmail:
    command: hoot
    args: [serve]
    env:
      HOOT_PROVIDER: google
      HOOT_ACCOUNT: gmail
      HOOT_GOOGLE_CLIENT_ID: "<id>.apps.googleusercontent.com"
      HOOT_GOOGLE_CLIENT_SECRET: "<desktop client secret>"
      HOOT_TIMEZONE: Australia/Sydney
      DBUS_SESSION_BUS_ADDRESS: "unix:path=/run/user/1000/bus"
```

## Fixture plan (Agent C)
- Recorder: add Google keys (`labelIds`, `threadId`, `historyId`, `internalDate`, `sizeEstimate`, `snippet`,
  `payload`, `partId`, `mimeType`, `filename`, `headers`, `attachmentId`, `nextPageToken`, `resultSizeEstimate`,
  `messagesTotal`, `messagesUnread`, `threadsTotal`, `threadsUnread`, `labelListVisibility`, `messageListVisibility`,
  `summary`, `description`, `htmlLink`, `hangoutLink`, `conferenceData`, `entryPoints`, `recurringEventId`,
  `originalStartTime`, `responseStatus`, `transparency`, `iCalUID`, `etag`, `kind`); `ENUMS` += `kind`
  (`calendar#event`, `gmail#…` only), `status`, `transparency`, `responseStatus`, `type` (label `system|user`),
  system label ids (`INBOX`, `UNREAD`, `SENT`, `DRAFT`, `TRASH`, `SPAM`, `STARRED`, `IMPORTANT`, `CATEGORY_*`).
- Header objects `{name, value}`: keep `name` if in a header allowlist (From, To, Cc, Subject, Date,
  Content-Type, Content-Transfer-Encoding, MIME-Version); fake every `value` by header kind (address → `Person N
  <userN@example.com>`, Subject → `Subject N`, Date → shifted RFC 2822, Content-Type → keep media type +
  `charset` only); drop all other headers (Received, DKIM, Message-ID, X-* leak hosts/IPs).
- `body.data` (base64url): decode, replace with `Lorem ipsum … N` (HTML-wrapped if HTML), re-encode; `size` recomputed.
- `snippet` → lorem; `internalDate` (ms epoch string) → shifted like timestamps; `historyId` → `0`.
- Ids: Gmail hex ids → `fake` hex counters `f0000000000000N` style (same length, hex — note: the `FAKE`
  prefix is impossible in hex; guard exception: 16-hex values starting `f000000`); `Label_\d+` → `Label_N`;
  event ids → `fakeevent…N` (base32hex-safe `[a-v0-9]`); `etag` → `"FAKEetagN"`; page tokens → `FAKEpagetokenN`.
- Guard: allow hosts `gmail.googleapis.com`, `www.googleapis.com`, `oauth2.googleapis.com`, `accounts.google.com`,
  `calendar.google.com`, `meet.google.com` only with fake paths; `gmail.com`/`googlemail.com` addresses already
  rejected (consumer domains); add Gmail id rule (16-hex not starting `f000000`) and base64url body rule
  (`body.data` must decode to lorem text).

## Risks / notes for the implementer
- Do not reintroduce OOB. Do not bind `0.0.0.0`/`localhost`.
- `snippet` and headers are user content → Envelope only. Label **names** are user content.
- Concurrency for metadata fetches stays ≤4 (Gmail per-user quota 250 units/s; get = 5 units).
- Google Calendar `timeMin/timeMax` are RFC 3339 with offset; naive inputs keep the existing HOOT_TIMEZONE rules.
