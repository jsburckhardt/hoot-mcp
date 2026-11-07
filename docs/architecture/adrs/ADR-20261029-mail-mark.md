# ADR-20261029-mail-mark: Opt-in `mark_read` via `Mail.ReadWrite`

- **Status:** Accepted
- **Date:** 2026-10-29
- **Work item:** docs/work/20261029-mark-read (issue #40)
- **Supersedes:** — (amends ADR-20261026-scope-capability-model: first enabled write capability)

## Context
The owner wants an agent to mark listed emails as read. Microsoft Graph has **no scope narrower than
`Mail.ReadWrite`** that allows changing a message's `isRead`: `Mail.Read` cannot, and there is no
"flags only" scope. `Mail.ReadWrite` also allows moving, editing and deleting messages (not sending:
that is `Mail.Send`). hoot must stay read-only by default and keep the write surface tiny and auditable.

## Decision
We will add capability **`mail.mark`**:

| Capability | Flag | Scopes | Tools | Version |
|---|---|---|---|---|
| `mail.mark` | `HOOT_ALLOW_MAIL_MARK=true` | `Mail.ReadWrite` | mark_read | v0.3.0 |

- **Per server instance = per account opt-in.** The flag is read from the environment of each
  `hoot serve` (one per `HOOT_ACCOUNT`, ADR-20261028-multi-account) and of `hoot login`.
- **Login:** with the flag set, `hoot login` requests `Mail.ReadWrite` **instead of** `Mail.Read`
  (it implies read; one grant, not two). Without it, exactly the v0.2 read-only scopes are requested.
- **Registration:** `mark_read` exists iff the flag is `true` AND the account's token cache shows
  `Mail.ReadWrite` granted AND granted ⊆ enabled scopes (scope-capability-model rules 3/5). Mail read
  tools register whether `Mail.Read` or `Mail.ReadWrite` was granted.
  Flag without scope → tool absent, one WARNING log naming `hoot login --account NAME` (never an
  address); `hoot status` shows the same hint. Silent token refresh then asks only for the scopes
  the cache was granted, so read tools keep working until re-consent.
- **One narrowly typed write:** `GraphClient.set_message_read(id, is_read: bool)` sends
  `PATCH /me/messages/{id}` with body exactly `{"isRead": <bool>}`; the id is validated/encoded by
  `validate_write_id` (strict `[A-Za-z0-9_\-=+]`, no `/`, no `%` in the segment); the response body is
  discarded unread. No generic write method exists: the PATCH has its own code path.
- **Enforcement is a production write guard** in the client's HTTP transport: any non-GET request is
  rejected before sending unless it is `PATCH` to
  `^https://graph\.microsoft\.com/v1\.0/me/messages/[A-Za-z0-9_\-=+]+$` with body exactly
  `{"isRead": <bool>}`. Retries reuse
  the GET logic but only on 429/503 **with** `Retry-After` (safe: the PATCH is idempotent).
  A runtime recording test (every registered tool called once) and an AST scan of `src/` are **smoke
  checks** only; the guard is the enforcement.
- **Tool:** `mark_read(ids: 1..50 unique ids, read: bool = true)` →
  `{results: [{id, status: ok|not_found|error, error_code?}], updated: n}`; `error` means outcome unknown
  (not "unchanged"). One overall 60 s deadline per call; ids left when it expires → `error`/`timeout`.
  INFO log of the changed count only (no ids). All ids are validated
  before any request. No message content is returned (ids are the caller's own). Annotations:
  `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=true`, `openWorldHint=true`.
  The change is **undo-able** per id (`read=false`), but hoot keeps **no record of the previous
  state**, and by paging `list_messages` an agent can mark the whole mailbox read. MCP clients
  SHOULD require user approval for `mark_read`. Flag + consent but over-scoped → tool absent + WARNING.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Request `Mail.Read` + `Mail.ReadWrite` | Explicit read grant | Two grants, same power | Redundant; ReadWrite implies read |
| Generic `patch(path, body)` on the client | Reusable for future writes | Any field/endpoint reachable from a bug | Not auditable; violates least surface |
| Always-on mark (no flag) | Simpler | Every user holds `Mail.ReadWrite` | Violates read-only default |
| Graph `$batch` | One request for 50 ids | POST endpoint carrying arbitrary sub-requests | Wider surface than one typed PATCH |

## Consequences
- Positive: one opt-in write with a fixed body; invisible unless doubly opted in per account.
- Negative / residual risk: the **token** can move, edit and delete mail (not send). A bug or a
  compromised process holding the token could do so; hoot's code cannot (no such request is
  constructible). Mitigated by opt-in per account, the transport write guard, and owner review of any
  change to `graph/client.py` (high risk tier). Revoke at https://account.live.com/consent/Manage.
- Turning the flag off later leaves `Mail.ReadWrite` consent in place: `hoot status` warns (excess
  scope) until the owner revokes consent and logs in again.

## Amendments
- 2026-11-07 (#58, ADR-20261107-mail-move): the mark PATCH is no longer the only non-GET request. The guard also
  allows exactly `POST /v1.0/me/messages/{id}/move` with body `{"destinationId": <write id>}` (dedicated
  `move_message`); JSON bodies with duplicate keys are rejected for both. `HOOT_ALLOW_MAIL_MOVE` shares the
  `Mail.ReadWrite` grant; silent refresh and `hoot status` treat both flags alike.

## Related
- Core-components: CC-tool-registry, CC-config, CC-auth, CC-graph-client
- ADRs: ADR-20261026-scope-capability-model, ADR-20261028-multi-account, ADR-20261026-errors-logging
