# ADR-20261102-google-provider: Google (Gmail + Calendar) as a second provider per server

- **Status:** Accepted
- **Date:** 2026-11-02
- **Work item:** docs/work/20261102-gmail (issue #42)
- **Supersedes:** — (amends ADR-20261026-scope-capability-model and ADR-20261029-mail-mark per provider)

## Context
The owner wants Gmail and Google Calendar with the same least-privilege, read-only-by-default model as
Outlook.com. Research: docs/work/20261102-gmail/research.md (scopes, endpoints, verification, measurements).

## Decision
### Provider selection and config
- `HOOT_PROVIDER` = `microsoft` | `google` (exact lower-case after strip; unset/empty → `microsoft`, so every
  existing setup is unchanged). One server process = one provider + one account (`HOOT_ACCOUNT` unchanged).
  `hoot login|logout|status` take `--provider microsoft|google` (default `microsoft`). Like `--account`, they do
  not select by `HOOT_PROVIDER` and print a stderr warning if it is set and differs — env never redirects a
  sign-in. `hoot serve` has no flag: it is bound by `HOOT_PROVIDER` + `HOOT_ACCOUNT`.
- Google config: `HOOT_GOOGLE_CLIENT_ID` (full match `^[0-9]{1,30}-[a-z0-9]{1,64}\.apps\.googleusercontent\.com$`),
  `HOOT_GOOGLE_CLIENT_SECRET` (full match `^[A-Za-z0-9_\-]{8,128}$`; never echoed, `repr=False`, redacted).
  Both required when provider is google (`ConfigError` naming the variable, never the value); ignored
  otherwise. `HOOT_CLIENT_ID` is not required for google. `HOOT_TIMEZONE`, `HOOT_LOG_LEVEL`,
  `HOOT_KEYRING_TIMEOUT`, `HOOT_ALLOW_MAIL_MARK` behave identically. `HOOT_ALLOW_CALENDAR_WRITE` stays inert.

### Capabilities and scopes (provider column added to the scope-capability table)
| Capability | Flag | Microsoft | Google | Tools |
|---|---|---|---|---|
| `mail.read` | always | `Mail.Read` | `https://www.googleapis.com/auth/gmail.readonly` | list_folders, list_messages, get_message, search_messages |
| `calendar.read` | always | `Calendars.Read` | `https://www.googleapis.com/auth/calendar.events.readonly` | list_events, get_event, search_events |
| `mail.mark` | `HOOT_ALLOW_MAIL_MARK` | `Mail.ReadWrite` (replaces `Mail.Read`) | `https://www.googleapis.com/auth/gmail.modify` (replaces `gmail.readonly`) | mark_read |
- Google has no `offline_access`; offline access is `access_type=offline`. No `openid`/`email`/`profile` requested.
- Over-scope rule, gating rules 1–8 and the mail-mark registration rules apply unchanged per provider
  (scope keys compared exactly; Google scope URLs are not prefix-stripped). Mail reads register with
  `gmail.readonly` or `gmail.modify`.
- `calendar.events.readonly` (sensitive) instead of `calendar.readonly`: events only, primary calendar; no
  settings, ACLs or calendar list.
- **Honest limitation:** Gmail scopes are *restricted*. `gmail.modify` = "read, compose, and send" (not
  permanent delete) — the token behind `mark_read` is **more powerful on Google than `Mail.ReadWrite`**
  (it can send). The code can still only send the one guarded POST.

### Publishing status (owner's own Google Cloud project, bring-your-own client)
Documented in README; recommended **External + In production, unverified, personal use**: one-time
"unverified app" click-through, ≤100 users ever, no 7-day refresh expiry (Google ties that to Testing only;
confirmed live in Verify). Alternative: Testing (100 listed test users, **refresh token expires 7 days after
consent** → weekly `hoot login`). Full verification (homepage on verified domain, privacy policy, demo video,
annual CASA assessment) is Google vetting an app for distribution and is out of scope.

### Tool mapping (same names; same output models unless listed)
- `list_folders` ↔ Gmail labels: `GET users/me/labels`, then `GET users/me/labels/{id}` for counts (≤100 labels,
  system labels first, concurrency ≤4). `id` = label id, `parent_id` = null, `child_count` = 0,
  `unread_count`/`total_count` = `messagesUnread`/`messagesTotal`; envelope `display_name` = label name.
  `include_children` accepted, no effect (labels are flat; `/` nesting stays in the name).
- `list_messages(folder, unread_only, limit, before, cursor)`: well-known map `inbox→INBOX`, `sentitems→SENT`,
  `drafts→DRAFT`, `deleteditems→TRASH`, `junkemail→SPAM`, `msgfolderroot→` (no label: all mail);
  `archive`, `outbox`, `scheduled` → `invalid_input`; otherwise a validated label id. `unread_only` → add
  `UNREAD` to `labelIds`; `before` → `q=before:<unix seconds>` (Gmail's `before:` with epoch is strict).
  `includeSpamTrash=true` only for TRASH/SPAM. Then per id `GET messages/{id}?format=metadata&metadataHeaders=
  From&metadataHeaders=Subject` (concurrency ≤4) → `received` = `internalDate` (ms → UTC `Z`), `is_read` = no
  `UNREAD` label, `has_attachments` = null (not in metadata; documented difference), envelope `subject`,
  `from_name`, `from_address` (parsed with `email.utils.parseaddr`), `preview` = `snippet` (HTML entities
  unescaped). Order = Gmail's (newest first). Cursor: opaque base64url JSON `{v:1, p:"g", t:<nextPageToken
  ≤512 chars [A-Za-z0-9_-]>, h:<16-hex SHA-256 prefix of folder|unread_only>}`; mismatched `h`, wrong `p`
  or malformed → `invalid_input`. `before`+`cursor` exclusive (as today).
- `get_message(id)`: `format=full`; MIME walk (depth ≤10, ≤200 parts), first `text/plain` non-attachment
  part preferred, else first `text/html` → existing `html_to_text` (`body_was_html=true`); base64url
  decode, charset from `Content-Type` (fallback utf-8, `errors="replace"`); decoded body capped at `BODY_LIMIT`
  before sanitising. `has_attachments` = any part with `filename` and `body.attachmentId`. Headers
  From/To/Cc/Subject from `payload.headers` (first occurrence; `email.header.decode_header` for RFC 2047).
- `search_messages(query, limit)`: `messages.list?q=<term>` then metadata as above. The term passes the
  existing `search_term` checks; Gmail operators (`from:`, `is:unread`) allowed — this **is** Gmail's search
  syntax (difference: Microsoft wraps the term in KQL quotes). Length ≤256. No cursor (same as today).
- `list_events(start, end, limit)`: `GET calendar/v3/calendars/primary/events?singleEvents=true&orderBy=startTime&
  timeMin=<start RFC3339>&timeMax=<end>&timeZone=<HOOT_TIMEZONE>&maxResults=50&pageToken` (≤5 pages).
  Mapping: `summary→subject`, `location→location`, `description` (first 255 chars)→`body_preview`,
  `organizer.displayName/email`, `start/end.dateTime|date` (+`timeZone`), `is_all_day` = `date` present,
  `is_cancelled` = `status=="cancelled"`, `show_as` = `transparency=="transparent"`→`free` else `busy`,
  `type` = `recurringEventId` ? `occurrence` : `singleInstance`, `series_master_id` = `recurringEventId`.
- `get_event(id)`: `GET …/events/{id}?timeZone=…`; `attendees[].displayName/email/responseStatus`
  (`needsAction|declined|tentative|accepted`, verbatim) and `optional`→`type` (`optional|required`),
  `hangoutLink` or first `conferenceData.entryPoints[].uri` (video) → `join_url`; body = `description` (HTML
  possible → `html_to_text`).
- `search_events(query, start, end, limit)`: Google `q` server-side (fields per Calendar docs: summary,
  description, location, attendee/organizer names and emails — **wider** than the Microsoft client-side scan).
  `scanned` = items returned, `scan_capped` = page cap hit with `nextPageToken` pending, `scanned_until` as today.
- `mark_read(ids, read)`: per id `POST gmail/v1/users/me/messages/{id}/modify` with body **exactly**
  `{"removeLabelIds":["UNREAD"]}` (read=true) or `{"addLabelIds":["UNREAD"]}` (read=false); response discarded
  unread; same 50-id cap, deadline, statuses, annotations and logging as ADR-20261029-mail-mark.

### Ids, hosts and the Google write guard
- Ids (validated before any request, also re-validated on output metadata):
  Gmail message `^[0-9a-f]{8,32}$`; label `^[A-Za-z0-9_]{1,64}$`; Calendar event `^[A-Za-z0-9_]{1,1024}$`
  (base32hex + instance suffix); calendar id fixed `primary`. Paths are built from validated segments only
  (no `%`-encoding needed; any other char → `invalid_input`).
- `GoogleClient` (own module, own `httpx2.AsyncClient`) may only reach `https://gmail.googleapis.com/gmail/v1/users/me/…`
  and `https://www.googleapis.com/calendar/v3/calendars/primary/events…`. Pagination uses `pageToken` values
  (`^[A-Za-z0-9_\-]{1,512}$`), never URLs, so there is no next-link SSRF surface.
- **Transport write guard** (`_GoogleWriteGuard` → `check_google_request`), enforcement before sending:
  GET only to the two prefixes above with empty body; the only other request is `POST` whose URL fullmatches
  `^https://gmail\.googleapis\.com/gmail/v1/users/me/messages/[0-9a-f]{8,32}/modify$` (no query) with JSON body
  exactly `{"removeLabelIds":["UNREAD"]}` or `{"addLabelIds":["UNREAD"]}`. Anything else → `WriteGuardError`.
  OAuth endpoints (`oauth2.googleapis.com`) are reachable only from the auth module's client with its own guard
  (ADR-20261102-google-oauth). `accounts.google.com` is never called by hoot.
- Errors map to the existing fixed `GraphError` codes (renamed concept "provider error", same class):
  400→`invalid_input`, 401→`auth_required`, 403 with reason `rateLimitExceeded`/`userRateLimitExceeded`→`throttled`
  (after retries), other 403→`forbidden`, 404→`not_found`, 429/503 (and rate-limit 403) with `Retry-After` → retried ≤3 then `throttled` (see Amendments).
  Correlation id: none is exposed by Google; messages carry no request id.

### Module layout
`src/hoot/google/{__init__.py, oauth.py, loopback.py, client.py, validation.py}`;
tools `src/hoot/tools/{gmail.py, gmail_mark.py, gcal.py}` (reuse models from `mail.py`/`calendar.py`);
`hoot.auth` gains a provider dispatch (`hoot.auth.backend(config)`); `ToolDeps` gains `google: GoogleClient | None`;
`CAPABILITIES[*].factories` become per-provider. Ownership: CC-google-auth, CC-google-client, CC-tool-registry.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Generalise `GraphClient` to any base URL | One client | Graph OData/nextLink/guard semantics mixed with Google's | Two small guarded clients are easier to audit |
| One server serving both providers | Fewer processes | Agent/injection could pick the provider; mixed tokens | Same reasoning as ADR-20261028-multi-account |
| `gmail.metadata` + labels for list | Narrower | Cannot read bodies or use `q` | Breaks get/search |
| `calendar.readonly` | Calendar list possible | Wider (settings, ACLs) | Not needed |
| IMAP | Generic | `mail.google.com` scope (full, delete) | Over-privileged |
| `hoot-mcp[google]` extra | Keeps deps optional | Nothing to make optional (0 new packages) | Not needed |

## Consequences
- Positive: Gmail/Google Calendar with identical tool names and models; no new dependency; per-provider guard.
- Negative: list tools make N+1 requests (Gmail list returns ids only); `has_attachments` null in lists;
  `include_children` inert; Google search semantics differ; `gmail.modify` token can send mail; Testing apps
  re-login weekly.
- Follow-ups: implementation PR per docs/work/20261102-gmail/plan.md; flip this ADR to Accepted there.

## Related
- Core-components: CC-google-client, CC-google-auth, CC-tool-registry, CC-config, CC-cli, CC-fixtures
- ADRs: ADR-20261102-google-oauth, ADR-20261026-scope-capability-model, ADR-20261029-mail-mark, ADR-20261028-multi-account, ADR-20261026-untrusted-content

## Amendments
- 2026-11-02 (#42 implementation): the Google client retries only 429, 503 and rate-limit 403 responses that
  carry `Retry-After` (≤3); other 5xx are not retried. Registry: `Capability.scopes` and `.factories` are keyed by
  provider, `scope_key` compares Google scopes exactly, `ToolDeps` gains `require_graph()`/`require_google()`
  (CC-tool-registry Amendments). `list_events`/`search_events` request one page of `limit` / 100 events instead of 50 × ≤5 pages (same output; `truncated` / `scan_capped` = `nextPageToken` pending). Status Accepted with the implementation PR; the 7-day refresh claim for
  In-production unverified apps is still pending live confirmation (plan AC-12).
- 2026-11-03 (#55, v0.5.0): **configured non-primary calendars.** `HOOT_GOOGLE_CALENDARS` (default `primary`)
  lists ≤10 comma-separated `id` / `alias=id` entries; ids fullmatch `[A-Za-z0-9][A-Za-z0-9@.#_+\-]{0,253}`
  (no `/ ? % =`, whitespace or leading `.`), aliases `[a-z0-9][a-z0-9-]{0,31}`; all aliases and ids distinct;
  errors name the variable and entry number only. Ignored with a warning for Microsoft. No new scope
  (`calendar.events.readonly` already reads every calendar the user can see) and no `calendarList`
  discovery: only configured ids are reachable. Supersedes "calendar id fixed `primary`" above: the client
  builds `calendar/v3/calendars/{quote(id, safe='')}/events[/{eventId}]` (id percent-encoded exactly once)
  and refuses unconfigured ids (`invalid_input`, no request). The write guard (`check_google_request(...,
  calendars)`, allowlist from the client) allows calendar GETs only when the single raw `{id}` segment is
  `[A-Za-z0-9._-]|%XX` (uppercase hex), decodes (UTF-8, strict) to a configured id **and** equals that id's
  canonical encoding byte for byte — double encoding, `%2F`, lowercase/needless escapes, raw `@`/`+` and extra
  segments are rejected; still no non-GET calendar request. Tools: `list_events`/`search_events` call
  `GoogleClient.list_events_many` (all selected calendars concurrently, ≤4 at once, ONE overall deadline,
  per-calendar failures returned), request `limit` (search: 100) per calendar, merge by wall-clock start
  (stable, calendar order on ties) and cut to `limit`; `truncated` = any calendar truncated or more merged
  than `limit`. Search: when a calendar is capped, `scanned_until` = the earliest last-scanned start among
  capped calendars and later matches of other calendars are dropped so the result is complete up to it;
  `scanned` = matches inspected across calendars. Optional input `calendar` (alias or id) selects one;
  unknown → fixed ToolError listing the configured labels (input never echoed). Each event and
  `get_event` output gain `calendar` (alias, else id — configuration, emitted as metadata outside the
  envelope); `not_found`/`forbidden` per calendar → `calendar_errors[{calendar, error}]`, other errors
  or every calendar failing fail the call. `get_event` optional `calendar`, default `primary` if
  configured, else the first entry. Google calendar tools now use Google-only models (`GoogleListEventsIn`,
  `GoogleEventsOut`, …) that are strict supersets of the Microsoft ones; Microsoft schemas are unchanged.
