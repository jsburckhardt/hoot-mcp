# ADR-20261107-mail-move: Opt-in `move_messages` to owner-configured folders

- **Status:** Accepted
- **Date:** 2026-11-07
- **Work item:** docs/work/20261107-mail-move (issue #58)
- **Supersedes:** — (amends ADR-20261029-mail-mark: the mark PATCH is no longer the only non-GET request;
  amends ADR-20261026-scope-capability-model: second Microsoft write capability, first one gated by a list)

## Context
The owner wants an agent to file Outlook messages into a folder of his choosing (first: `ole`). Graph moves a
message with `POST /me/messages/{id}/move` and body `{"destinationId": "<folder id or well-known name>"}`; it
needs `Mail.ReadWrite` (no narrower scope), the grant `mail.mark` already uses. Graph returns the moved message
with a **new id**. A move is reversible by hand, but a move into Deleted Items, Junk or an obscure folder can
hide mail from the owner, so the destination must not be chosen by the agent.

## Decision (owner decisions, #58)
| Capability | Flag | Extra config | Scopes (Microsoft) | Google | Tools | Version |
|---|---|---|---|---|---|---|
| `mail.move` | `HOOT_ALLOW_MAIL_MOVE=true` | `HOOT_MAIL_MOVE_FOLDERS` (non-empty) | `Mail.ReadWrite` | none (`gmail.modify` since #60, Amendments) | move_messages | v0.6.0 |

1. **Gating.** `move_messages` is registered iff provider `microsoft` AND the flag is `true` AND
   `HOOT_MAIL_MOVE_FOLDERS` is non-empty AND `Mail.ReadWrite` is granted AND granted ⊆ enabled scopes. Flag on
   with an empty allowlist → tool absent, one WARNING naming both variables (never values). `enabled_capabilities`
   adds `mail.move` only when flag, provider and allowlist all hold, so a useless flag never widens login scopes.
2. **Scopes.** `CAPABILITY_SCOPES[mail.move] = Mail.ReadWrite`; login requests `Mail.ReadWrite` instead of
   `Mail.Read` (existing `SCOPE_IMPLIES`). With mark and move both on the request is unchanged (one grant). The
   over-scope check accepts `Mail.ReadWrite` when only move is on. Silent refresh and `hoot status` treat both
   `Mail.ReadWrite` capabilities alike (`MAIL_READWRITE_CAPS`): without that grant both are dropped from the
   refresh request so reads keep working, and status names each flagged tool that is unavailable.
3. **Google: not supported (deliberate follow-up; superseded by Amendments #60).** `mail.move` has no Google scopes entry, exactly like
   `calendar.write`, so it can never be enabled for provider `google`; `HOOT_MAIL_MOVE_FOLDERS` is ignored there
   with a WARNING and `hoot status` says the flag has no effect. A Gmail equivalent (label add/remove) would be a
   separate issue and ADR.
4. **Destination allowlist `HOOT_MAIL_MOVE_FOLDERS`.** Comma-separated display names; each entry 1–64 chars of
   ASCII letters, digits, space, `-`, `_`, `.`, no leading/trailing space (each entry is stripped first, see Amendments), at most 10,
   distinct case-insensitively. Errors name the variable and entry position, never the value. ASCII only for now
   (a non-ASCII folder name needs a follow-up; it cannot be configured today).
5. **Tool** `move_messages(ids: 1..50 unique, folder: str)`. `folder` must equal a configured name
   (case-insensitive, `casefold`) or the call fails **before any request**. Ids pass the strict write validator
   (`[A-Za-z0-9_\-=+]`, no `/`) and uniqueness before any request.
6. **Folder resolution at call time.** `GET /me/mailFolders?$filter=displayName eq '<name>'&$top=2&$select=id,displayName`
   with the **configured** spelling, via a typed `Query.display_name` (validated against the same regex; OData
   literal escaped by doubling `'`, defence in depth since the regex excludes quotes). **Top-level folders only**
   (children of the mailbox root, e.g. siblings of Inbox): searching nested folders needs a recursive walk and is
   left as a follow-up. Results are re-checked (`displayName` equal case-insensitively); zero or more than one
   match, a pending nextLink, or a returned id failing `validate_write_id` → `ToolError`, no move. Folders are
   never created.
7. **Client.** New dedicated `GraphClient.move_message(message_id, folder_id) -> new_id`: validates both ids,
   builds the URL `…/v1.0/me/messages/{id}/move` and the body `{"destinationId": folder_id}` itself (own code path
   `_send_move`, the only `self._http.post`), reads only the `id` of the response and returns it after
   `validate_write_id`; missing/invalid → `graph_error` (the move may have happened). No generic write method.
8. **Write guard.** The production transport guard now allows exactly: GET to Graph v1.0 without body; `PATCH`
   to `WRITE_URL_RE` with body exactly `{"isRead": bool}`; `POST` to
   `^https://graph\.microsoft\.com/v1\.0/me/messages/[A-Za-z0-9_\-=+]+/move$` (no query/fragment) with body exactly
   `{"destinationId": <[A-Za-z0-9_\-=+]{1,512}>}`. Bodies with duplicate JSON keys are rejected. Everything else
   (copy, other paths, extra keys, query strings, PATCH to `/move`, POST to the mark URL…) is blocked before sending.
9. **Retries.** POST move is **not idempotent** (a repeat moves nothing but fails, and an ambiguous failure may
   have moved the message). It is retried only on **429 with `Retry-After`** (Graph rejects throttled requests
   before processing them), never on 503, timeouts or transport errors; those report `error` = outcome unknown.
10. **Output.** `{results: [{id, status: ok|not_found|error, error_code?, new_id?}], moved: n}` in input order;
    `new_id` only on `ok`. Never a content field. One overall 60 s deadline for the moves (`MOVE_DEADLINE_S`);
    leftovers → `error/timeout`. Auth lost on the first move → the normal sign-in error; later → leftovers
    `error/auth_required`, no further requests. Annotations: `readOnlyHint=false`, `destructiveHint=false`
    (reversible by moving back by hand), `idempotentHint=false`, `openWorldHint=true`. The description says it
    only moves into the configured folders (listed by name) and returns no content.
11. **Logging.** INFO `move_messages moved N message(s)`; never ids, folder ids, folder names or message data.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Agent passes any folder id | Flexible | Agent (or injected content) can move mail into Deleted Items/Junk | Hides mail from the owner |
| Allow well-known names (`deleteditems`, `archive`) | No lookup | Same as above; `deleteditems` ≈ delete | Destination must be owner-chosen |
| Configure folder ids instead of names | No lookup request | Ids are opaque, change with tenant moves, hard for the owner to obtain | Names are what the owner knows |
| Create the folder if missing | Convenience | A second write endpoint (`POST /mailFolders`) | Wider write surface |
| Recursive search of nested folders | Finds any folder | Many requests, ambiguity across parents | Follow-up if needed |
| Generic `post(path, body)` | Reusable | Any endpoint reachable from a bug | Not auditable |
| Retry 503/timeouts like reads | Fewer transient errors | May double-apply / mis-report a non-idempotent write | Unknown outcome is reported instead |

## Consequences
- Positive: one more narrowly typed write; destination is owner configuration, never agent input; invisible
  unless flag + allowlist + consent per account.
- Negative / residual risk: the `Mail.ReadWrite` token already allowed moves (ADR-20261029-mail-mark); hoot's
  code now also sends one. An injected agent can move up to 50 messages per call (and by paging the whole mailbox)
  into a configured folder, hiding them from the Inbox; hoot keeps no record of where they were. MCP clients
  SHOULD require user approval for `move_messages`. Message ids change on move: agents must use `new_id`.
- `graph/client.py` and the guard stay high-risk-tier files (owner review).

## Amendments
- 2026-11-07 (#58, review round 1): (a) `HOOT_MAIL_MOVE_FOLDERS` entries are now **stripped individually** before
  validation (`" a , b "` → `("a", "b")`), replacing "entries are not trimmed" in Decision 4: the whole value was
  already stripped, so first/last entries tolerated spaces that middle ones did not. Names still cannot start or
  end with a space. (b) The `folder` input schema publishes the configured names as a JSON-schema `enum`;
  validation stays case-insensitive (`casefold`). (c) A failed folder lookup (other than `auth_required`) raises a
  fixed `folder lookup failed (<error_code>); no message was moved` — never Graph's text — and sends no POST.
  (d) The guard's `destinationId` length bound is derived from `MAX_ID_LENGTH` (still 512). (e) The 60 s budget
  covers the moves only; the folder lookup is bounded separately by the Graph client's per-call deadline.
- 2026-11-07 (#60, Gmail, owner-approved; **supersedes Decision 3**): `mail.move` is available for provider
  `google`. (a) **Scope:** `GOOGLE_CAPABILITY_SCOPES[mail.move] = gmail.modify` (the scope `mark_read` already
  uses; no narrower Gmail scope can change labels). Move-only, mark-only and both request exactly `gmail.modify`
  (+ `calendar.events.readonly`) instead of `gmail.readonly`; the over-scope check accepts `gmail.modify` with
  either flag. Google silent refresh sends no scopes (refresh token only), so nothing changes there; without the
  grant the tool is simply not registered (WARNING naming `hoot login --provider google`). `hoot login` prints the
  gmail.modify-can-send warning when either flag enables its capability; `hoot status` warns per flagged tool when
  gmail.modify is not granted and when the folder list is empty. (b) **Gating:** identical to Microsoft — flag +
  non-empty `HOOT_MAIL_MOVE_FOLDERS` + `gmail.modify` granted + not over-scoped; `HOOT_MAIL_MOVE_FOLDERS` is now
  parsed for both providers (same validation; names are Gmail **user-label** names, so nested labels containing
  `/` cannot be configured). (c) **Move = labels:** add the configured label and remove `INBOX` in ONE
  `POST users/me/messages/{hex}/modify`; the id does not change (`new_id` = input id); a message not in the Inbox
  still gets the label. (d) **Resolution:** `GoogleClient.resolve_move_label(name)` refuses names that are not
  configured (client constructed with `move_label_names`, no request), lists labels, and needs exactly one
  `type == "user"` label whose name fullmatches `MAIL_FOLDER_NAME_RE` and equals the configured name ignoring
  **ASCII** case (not `casefold`, so homoglyphs such as the Kelvin sign or long s neither match nor create
  ambiguity; non-matching names are ignored) (zero/multiple → `not_found` →
  fixed ToolError, nothing moved); labels are never created; system ids (`INBOX`, `SPAM`, `TRASH`, `UNREAD`,
  `STARRED`, `IMPORTANT`, `SENT`, `DRAFT`, `CHAT`, `CATEGORY_*`) never match. (e) **Guard:** besides the two mark
  bodies, `check_google_request` accepts that POST only with body byte-exactly
  `{"addLabelIds":["<id>"],"removeLabelIds":["INBOX"]}` where `<id>` fullmatches `Label_[0-9]+`, is not a system
  id, and is a **current** value of the client's name→id map (configured name → id of its latest resolution;
  written only by `resolve_move_label` in this process, never from tool input; a re-resolve replaces the old id,
  so a renamed label's id stops being accepted). Key order,
  whitespace, extra keys/ids, other remove ids and query strings are rejected. (f) Tool `tools/gmail_move.py`:
  same name and input/output models as the Microsoft tool, same per-id statuses, 60 s budget for the moves (the
  label lookup is bounded separately by the Google client's per-call deadline, as Amendment (e) for Graph),
  auth-lost handling and counts-only logging as `mark_read`; logs the gmail.modify send warning at registration.
  (g) **Retries:** unlike the Graph move (Decision: 429 with `Retry-After` only), the Gmail modify is idempotent
  (adding a label / removing `INBOX` twice has the same result), so it uses the client's standard policy:
  ≤3 retries on 429, 503 or rate-limit 403 **only when `Retry-After` is given**. (h) **Threads:** only the given
  message changes; if other messages of its thread keep `INBOX`, the conversation stays visible in the Inbox.
  Residual risk: as Decision text, plus the token's `gmail.modify` breadth (T13); undo by removing the label and
  re-adding `INBOX` in Gmail.

## Related
- Core-components: CC-tool-registry, CC-config, CC-auth, CC-graph-client
- ADRs: ADR-20261029-mail-mark, ADR-20261026-scope-capability-model, ADR-20261026-errors-logging,
  ADR-20261028-multi-account
