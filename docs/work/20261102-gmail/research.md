Status: done

# #42 Gmail + Google Calendar — research

Issue: [#42](https://github.com/jsburckhardt/hoot-mcp/issues/42). Sources fetched 2026-11-02 (Google pages
"last updated" 2026-04 … 2026-10). No code written; probes ran only in a throwaway
`ghcr.io/astral-sh/uv:python3.12-bookworm-slim` container.

## 1. Constraints from the repo
- One server per mailbox (`HOOT_ACCOUNT`, ADR-20261028-multi-account); tools take no account argument.
- Read-only default; writes need `HOOT_ALLOW_<CAP>` **and** granted scope; exactly-enabled scopes
  requested; over-scope disables writes (ADR-20261026-scope-capability-model).
- Tokens only in an allowlisted OS keyring, fail closed; never logged (ADR-20261026-auth-token-storage).
- Every user-content string inside a nonce `Envelope` (ADR-20261026-untrusted-content, CC-sanitiser).
- The only non-GET request is enforced by a **transport write guard**, not by convention (ADR-20261029-mail-mark).
- New runtime deps need an ADR with measured transitive counts (ADR-20261026-runtime-stack, CC-dependencies).
- Fixtures synthetic + scrubbed; guard allowlists only Microsoft/example hosts (CC-fixtures).

## 2. Device flow cannot be used (verified)
Google "OAuth 2.0 for TV and Limited-Input Device Applications", section *Allowed scopes*: "The OAuth 2.0
flow for devices is supported only for the following scopes": `email`, `openid`, `profile`,
`drive.appdata`, `drive.file`, `youtube`, `youtube.readonly`. **No Gmail and no Calendar scope.**
The Microsoft device-code UX therefore cannot be reused.

## 3. Installed-app ("Desktop app") flow — facts
From "OAuth 2.0 for Desktop Apps" (native-app):
- "Desktop apps are public clients and cannot keep secrets confidential. Always use PKCE" — the
  console still issues a client secret; the token endpoint lists `client_secret` as *Optional* for
  the code exchange and refresh. Desktop clients in practice send it; hoot treats it as required
  config but **not as a secret that protects anything** (still never logged/printed).
- PKCE: `code_challenge_method` supports `S256` or `plain`; we use S256 only.
- Redirect: loopback `http://127.0.0.1:<port>` or `http://[::1]:<port>`, "start an HTTP listener on a
  random available port" (any port accepted for Desktop clients, no registration).
- Manual copy/paste (OOB, `urn:ietf:wg:oauth:2.0:oob`) is **deprecated / no longer supported**. Our
  headless fallback therefore keeps the loopback `redirect_uri` and lets the user paste the URL the
  browser was redirected to (the page fails to load on a remote machine, but the address bar holds
  `code` and `state`). This is the same request Google sees; no OOB.
- Token response: `access_token`, `expires_in` (~1 h), `refresh_token` ("always returned for installed
  applications"), `scope` (space-delimited granted scopes), `token_type`, `id_token` only if an identity
  scope was requested, `refresh_token_expires_in` only for time-based access.
- Revocation: `POST https://oauth2.googleapis.com/revoke?token=…` (form body also accepted); revoking an
  access token revokes its refresh token too. Users can revoke at https://myaccount.google.com/permissions.
- Endpoints: `https://accounts.google.com/o/oauth2/v2/auth` (browser only, hoot never calls it),
  `https://oauth2.googleapis.com/token`, `https://oauth2.googleapis.com/revoke`.

## 4. Publishing status, verification and refresh-token lifetime (owner question)
Gmail scopes are **restricted** ([Restricted Scopes](https://support.google.com/cloud/answer/13464325):
`gmail.readonly`, `gmail.metadata`, `gmail.modify`, … are listed). Calendar scopes are *sensitive*
([Choose Calendar API scopes](https://developers.google.com/workspace/calendar/api/auth)). Three options:

**(a) External + Testing.**
- [Using OAuth 2.0 → Refresh token expiration](https://developers.google.com/identity/protocols/oauth2#expiration):
  "A Google Cloud Platform project with an OAuth consent screen configured for an external user type and a
  publishing status of 'Testing' is issued a refresh token expiring in 7 days, unless the only OAuth scopes
  requested are a subset of name, email address, and user profile".
- [Manage App Audience → Publishing status → Testing](https://support.google.com/cloud/answer/15549945):
  "limited to up to 100 test users listed in the OAuth consent screen"; a warning is shown; "Authorizations by
  a test user will expire seven days from the time of consent. If your OAuth client requests an offline access
  type and receives a refresh token, that token will also expire."
- Effect: `hoot login --account NAME` **every 7 days** per Google account.

**(b) External + In production, unverified ("personal use").**
- [When is verification not needed](https://support.google.com/cloud/answer/13464323): "**Personal Use apps:** If
  the app is for your personal use (fewer than 100 users), you and your limited number of users can continue
  using the app without going through verification (users will be allowed to click through 'unverified app'
  warning screens during sign-in)."
- [Manage App Audience → In production / OAuth user cap](https://support.google.com/cloud/answer/15549945):
  Google shows the **unverified-app warning** for sensitive/restricted scopes; **100 new users in total** over
  the project's lifetime (cannot be reset).
- Refresh-token expiry: Google's documents attach the 7-day expiry **only to publishing status "Testing"**
  (both quotes above); the expiration list in "Using OAuth 2.0" names no 7-day rule for production apps, and
  no Google page we found applies it to unverified production apps with restricted (Gmail) scopes. Expected
  behaviour is therefore the general rules only: revoked by the user; unused for 6 months; **"The user changed
  passwords and the refresh token contains Gmail scopes"**; >100 live refresh tokens per account per client
  (oldest silently invalidated); admin policy (Workspace only). **Not yet confirmed empirically** — the live
  test in Verify must keep a token >7 days (AC in plan) before the README states it as fact.
- Other caveats: Google reserves the right to restrict unverified apps; Advanced Protection accounts
  block most non-Google apps (same page).

**(c) Full verification (restricted scopes).**
[Verification requirements](https://support.google.com/cloud/answer/13464321): brand verification needs a
homepage "hosted on a verified domain you own" that describes the app and links the privacy policy; a privacy
policy; an "App functionality demonstration video"; scope justification; and, for restricted scopes only,
"an **annual security assessment** from a Google empanelled group of security assessors"
([Security Assessment](https://support.google.com/cloud/answer/13465431): CASA, "All applications must be
revalidated every year"). Google's pages do not state the assessor fee; it is paid to a third-party
assessor (not quantified here). Verification is Google vetting an app **for distribution to other people**;
for a single owner using their own client it adds no security to the owner's data (the token, scopes and
code are identical).

**Recommendation:** (b) for self-use — one-time click-through of the unverified-app warning, no weekly
re-login, ≤100 users is irrelevant for one owner. (a) is the safe default while trying things out.
(c) is out of scope. Owner decision D1 in plan.md.

## 5. Scopes
| Need | Narrowest scope | Class | Notes |
|---|---|---|---|
| Read mail, labels, profile | `gmail.readonly` | restricted | `gmail.metadata` cannot read bodies nor use `q` |
| Mark read/unread | `gmail.modify` | restricted | Narrowest scope for `messages.modify` (others: `mail.google.com/`, Workspace-only `gmail.modify.restricted`); Google describes it as "Read, compose, and send emails" (no permanent delete) — wider than Graph `Mail.ReadWrite`, which cannot send |
| Read events | `calendar.events.readonly` | sensitive | Narrower than `calendar.readonly` (no settings/ACLs/calendar list); covers `events.list/get` |
| Identity for `--expect` | none needed | — | `users.getProfile` (`emailAddress`) works with `gmail.readonly`/`modify`; avoids `openid email` and id_token parsing |

`gmail.modify` explicitly includes compose and **send**: the mark capability's blast radius on Google is
larger than on Microsoft. Must be stated in ADR + threat model.

## 6. API surface needed (all `userId=me`)
| Use | Request |
|---|---|
| Labels | `GET gmail.googleapis.com/gmail/v1/users/me/labels` (id, name, type only) + `GET …/labels/{id}` (messagesTotal, messagesUnread) |
| List | `GET …/users/me/messages?labelIds=…&q=…&maxResults≤500&pageToken=…&includeSpamTrash` → `{messages:[{id,threadId}], nextPageToken, resultSizeEstimate}` (ids only) |
| Metadata | `GET …/messages/{id}?format=metadata&metadataHeaders=From&metadataHeaders=Subject&metadataHeaders=Date` → `labelIds`, `snippet`, `internalDate`, headers |
| Body | `GET …/messages/{id}?format=full` → MIME `payload` tree (`mimeType`, `headers`, `body.data` base64url, `parts[]`, `body.attachmentId`) |
| Search | `messages.list?q=…` (Gmail search syntax) |
| Profile | `GET …/users/me/profile` → `emailAddress` |
| Mark | `POST …/users/me/messages/{id}/modify` body `{"removeLabelIds":["UNREAD"]}` / `{"addLabelIds":["UNREAD"]}`; returns a `Message` (discard unread) |
| Events | `GET www.googleapis.com/calendar/v3/calendars/primary/events?singleEvents=true&orderBy=startTime&timeMin&timeMax&timeZone&maxResults≤2500&pageToken&q` |
| Event | `GET …/calendars/primary/events/{eventId}?timeZone=…` |

Facts: Gmail message ids are lowercase hex (16 chars observed; spec says opaque string); label ids are
system upper-case (`INBOX`, `SENT`, `DRAFT`, `TRASH`, `SPAM`, `UNREAD`, `STARRED`, `IMPORTANT`,
`CATEGORY_*`) or `Label_<digits>`. Calendar event ids are base32hex `[a-v0-9]{5,1024}`; recurring
instances append `_YYYYMMDD[THHMMSSZ]`. `orderBy=startTime` requires `singleEvents=true`. `timeMax` is an
exclusive bound on **start**, `timeMin` exclusive on **end** (overlap semantics like Graph calendarView).
Calendar `q` searches summary, description, location, attendee/organizer name+email (wider than our
Microsoft client-side search). Error bodies: `{error:{code,message,status,errors[]}}`; 401/403/404/429,
`rateLimitExceeded`/`userRateLimitExceeded` come as 403 or 429.

## 7. Library options — measured
`uv init --bare` + `uv add <spec>` + `uv export | grep -c ==` in `ghcr.io/astral-sh/uv:python3.12-bookworm-slim`,
2026-11-02 (latest resolutions):

| Set | Packages (incl. itself) | Newly added on top of hoot's 43 |
|---|---|---|
| hoot today: `mcp==2.3.0 msal==1.39.0 keyring==25.7.0` (+httpx2 via mcp) | **43** | — |
| `google-auth` 2.62.0 alone | 6 (cryptography, cffi, pycparser, pyasn1, pyasn1-modules) | +3 (google-auth, pyasn1, pyasn1-modules) |
| `google-auth-oauthlib` 1.5.0 | 14 (+requests-oauthlib, oauthlib, requests…) | **+6** → 49 total (google-auth, google-auth-oauthlib, oauthlib, requests-oauthlib, pyasn1, pyasn1-modules) |
| `google-api-python-client` 2.201.0 | 22 (httplib2, protobuf, proto-plus, google-api-core, googleapis-common-protos, uritemplate, pyparsing, google-auth-httplib2…) | **+12** (+15 with oauthlib) |
| `httpx2==2.16.0` (own client) | 8 — already present | **+0** |

Qualitative:
- `google-auth-oauthlib.InstalledAppFlow.run_local_server` is **synchronous `requests`** + `wsgiref`; it
  would be a second HTTP stack in hoot's code (the AST rule allows the HTTP client only in one module), it
  binds `localhost` (not `127.0.0.1`) by default, and has no "paste the redirected URL" path (OOB removed).
  `google.oauth2.credentials.Credentials.refresh` needs a `google.auth.transport.requests.Request`
  (sync, `requests`). We would wrap/patch most of it anyway.
- The protocol we need is small: build an auth URL, PKCE S256 (`secrets`, `hashlib`, `base64`), a
  one-shot `127.0.0.1` listener (`http.server`, CLI-only), two form POSTs to the token endpoint, one to
  revoke. ~250 LOC, fully testable with `httpx2.MockTransport`. No JWT parsing (no id_token use).
- `google-api-python-client`: discovery documents, httplib2, protobuf — 12 extra packages, generated
  surface hard to audit, sync. Rejected (same reasoning as msgraph-sdk).

## 8. Existing code fit
- `GraphClient` is Graph-specific (base URL, OData `Query`, `Prefer` headers, nextLink, `_WriteGuard`).
  A Google client is a sibling with its own guard, not a generalisation (keeps both auditable).
- `hoot.auth.store` keys entries by `«client_id»[:«account»]`; Google client ids
  (`<digits>-<alnum>.apps.googleusercontent.com`) contain neither `:` nor `/`, but a provider prefix is
  still needed so a Microsoft GUID and a Google id can never collide and the stored format is explicit.
- Tool output models live in `tools/mail.py`/`calendar.py`; Google tools can import and reuse them.
- `html_to_text` (stdlib `html.parser`) in `tools/mail.py` is reusable for HTML-only MIME parts.
- `scripts/record_fixture.py` is Graph-shaped (OData URLs, `@odata.*`, Outlook-id regex,
  `ALLOWED_URL_HOSTS`); Gmail/Calendar payloads need extra keys, id shapes, base64url body handling and hosts.

## 9. Risks
- R1 7-day re-login in Testing (operational, owner-visible). Mitigation: clear `auth_required` message
  naming `hoot login --account NAME` and the cause hint; `hoot status` shows "Google Testing apps expire
  after 7 days" when the refresh fails with `invalid_grant`.
- R2 `gmail.modify` can send mail/drafts (token power ≫ mark). Mitigation: same opt-in + guard; louder docs.
- R3 Loopback listener: other local processes could race the port / send a forged callback → state check,
  single use, PKCE binds the code to our verifier.
- R4 Pasted URL in terminal history → read with `getpass` (no echo), code is single-use + PKCE-bound.
- R5 N+1 requests for list (Gmail list returns ids only) → bounded concurrency, quota (5 units/get).
- R6 Scrubber/guard currently fail on Google hosts in fixtures → must be extended in the same PR.

## 10. Open questions (for the owner)
1. Publishing status: recommended (b) In production unverified for self-use (see §4); owner decides (plan D1).
2. `hoot-mcp[google]` extra? Not needed: the chosen design adds **0** packages.
3. Should `hoot logout` revoke the Google grant (we can, cheaply) — proposed yes, best-effort.
4. Is `calendar.events.readonly` acceptable (primary calendar only, no calendar list)? Proposed yes.
