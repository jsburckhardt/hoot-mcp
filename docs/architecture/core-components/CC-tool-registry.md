# CC-tool-registry: MCP server and tool registry

- **Status:** Accepted
- **Type:** component
- **Owns paths:** `src/hoot/server.py`, `src/hoot/tools/**` (incl. `tools/mail_move.py`; Google tools `tools/gmail.py`, `tools/gmail_mark.py`, `tools/gmail_move.py`, `tools/gcal.py`), `tests/tools/**`, `tests/test_google_e2e.py`
- **Related ADRs:** ADR-20261026-stdio-transport, ADR-20261026-scope-capability-model, ADR-20261026-runtime-stack, ADR-20261029-mail-mark, ADR-20261107-mail-move

## Purpose
The only place tools are defined and registered with the MCP server, gated by capabilities.

## Touch triggers
New work touches this component if it:
- adds/changes a tool, its schema or capability
- changes server startup

## Rules
- MUST register tools only via `build_server(config, granted_scopes)` using `add_tool`
- MUST NOT use import-time `@tool` decorators
- MUST give every tool typed (pydantic) input and output models
- MUST route user content through CC-sanitiser: `content=True` specs carry an `Envelope`-typed output field built by `hoot.content.envelope`
- MUST set `extra="forbid"` on input models; `ToolSpec.kind` MUST equal its capability's kind
- MUST give write tools MCP `annotations` with `read_only_hint=False` (checked by `build_server`)
- MUST NOT send any non-GET request except `GraphClient.set_message_read` from `mark_read` and
  `GraphClient.move_message` from `move_messages` (enforced at runtime by the Graph client's transport write guard,
  CC-graph-client; `tests/tools/test_mail_mark.py` / `test_mail_move.py` calling every registered tool through a
  recording transport are smoke tests only)
- `ToolSpec.as_function` publishes each input field with its constraints/description (`Annotated[type, *metadata,
  Field(...)]`), so the MCP input schema matches the model (e.g. `minItems`/`maxItems`/`uniqueItems`; schema-contract test)
- MUST NOT write to stdout outside the protocol

## Interfaces
- `hoot.server.build_server(config, granted_scopes: frozenset[str], deps) -> MCPServer` (`deps` required) — the only
  registration point. Constructs `MCPServer(name="hoot")` (no `log_level`: mcp 2.3.0 calls
  `logging.basicConfig` in `__init__`), re-applies `RedactionFilter` to every root handler, then for each selected
  capability validates every spec and calls `add_tool(spec.as_function(), name=, description=, structured_output=True)`.
  Per spec, build raises `ValueError` if: `spec.capability != cap.name`; `spec.kind != cap.kind`; `spec.content` and
  the output model has no `hoot.content.Envelope`-typed field; the input model is not `extra="forbid"`; a `Kind.WRITE`
  spec without `annotations.read_only_hint is False`; duplicate name. `spec.annotations` is passed to `add_tool`.
  The registered argument model is re-derived with `extra="forbid"` (published input schema has
  `additionalProperties: false`; unknown keys are rejected). Afterwards `server.add_tool` raises `RuntimeError`.
- `hoot.server.run_stdio(config, granted_scopes, deps: ToolDeps)` — `setup_logging(config.log_level)` first, then
  `run_stdio_async()`; owns `deps` and awaits `deps.aclose()` (closes the Graph client) in `finally`.
  `python -m hoot.server` is a thin **test-only** entry (no granted scopes, `make_deps(load_config())`). The production
  entry is `hoot serve` (CLI): it reads granted scopes from auth (none when signed out; a missing
  `HOOT_CLIENT_ID` is a configuration error) and calls `run_stdio`.
- `hoot.tools.ToolSpec(name, description, input_model, output_model, handler, capability, kind: Kind, content=False, annotations: ToolAnnotations | None = None)`
  — pydantic in/out models; `handler: async (input_model) -> output_model`. `as_function()` exposes input fields as
  top-level keyword parameters so MCP input/output JSON schemas come from the models.
- `hoot.tools.Capability(name, kind: Kind.READ|WRITE, scopes, config_attr=None, factories=())`; `flag` is a property
  derived from `config_attr` (`HOOT_<CONFIG_ATTR>`); factory = `Callable[[deps], Sequence[ToolSpec]]`.
- `hoot.tools.CAPABILITIES`: read-only `MappingProxyType` — `mail.read`, `calendar.read` (read), `calendar.write`
  (write, `HOOT_ALLOW_CALENDAR_WRITE`, no tools), `mail.mark` (write, `HOOT_ALLOW_MAIL_MARK`, `Mail.ReadWrite`).
  `mail.read` factory: `hoot.tools.mail.mail_tools`; `mail.mark`: `hoot.tools.mail_mark.mail_mark_tools`. Tests monkeypatch
  `hoot.tools.registry.CAPABILITIES` / `hoot.tools.registry.enabled_capabilities`; there are no test-only parameters.
- `hoot.tools.scope_key(scope)`: strip, lower-case, then drop `https://graph.microsoft.com/` and
  `00000003-0000-0000-c000-000000000000/` prefixes.
- `hoot.tools.select_capabilities(config, granted_scopes)`: iterates the table; reads always; a write capability iff
  it is in `enabled_capabilities(config)` (`mail.mark` iff its flag; `calendar.write` never) AND its flag is true AND
  its scopes ⊆ granted AND granted ⊆ `capability_scopes(enabled)` (+ `offline_access`). Enabled + flagged but scope
  not granted → one WARNING `HOOT_ALLOW_… is set but its scope is not granted …` naming `hoot login --account NAME`
  (or `hoot login`), never an address. Read tools always register (`Mail.ReadWrite` covers mail reads). OIDC scopes `openid`, `profile`, `email`, `offline_access` are ignored for the
  over-scope check (ADR-20261026-scope-capability-model, Amendments).

- `hoot.tools.deps.ToolDeps(graph: GraphClient, config: Config)` — what factories receive in production;
  `make_deps(config)` builds one `GraphClient(token_provider=auth.get_access_token(config) (silent only),
  timezone=config.timezone)`. `hoot serve` passes `make_deps(config)` to `run_stdio`. `ToolDeps.aclose()` closes the client.
  Factories call `require_deps(deps)`: anything other than `ToolDeps` raises `TypeError` (wiring bug, fails build).
- `hoot.tools._meta` — validation for metadata returned OUTSIDE the envelope (shared by mail and calendar):
  `meta_id` (required id, `validate_id` charset/length, else `GraphError("graph_error")`), `optional_id` (malformed →
  `None`, dropped), `parse_datetime`/`meta_datetime` (parse ISO incl. 7 fraction digits; re-emit aware as UTC `…Z`
  full precision, naive as naive ISO; malformed → `None`).
- Tool errors: handlers catch `GraphError` and raise `mcp` `ToolError` with the fixed message
  (`auth_required` → ``Not signed in: run `hoot login` ``; others → `GraphError.message`). Any other exception →
  `ToolError` with the fixed `graph_error` message; only the exception type name is logged. Graph bodies never reach
  the client.

## Tools
All `mail.read` (kind READ, scope `Mail.Read`, `content=True`). One nonce per response; every user-content string
(subject, sender/recipient names+addresses, preview, body, folder names) is only in the `content: Envelope`
field; ids/dates/booleans/counts are top-level. List envelope keys are `"<index>.<field>"`.
- `list_folders(include_children=false)` → `/me/mailFolders` (+ one level `/childFolders` for up to 20 parents);
  `folders[{id, parent_id, unread_count, total_count, child_count}]`, `truncated` (any cap hit: 100 folders,
  20 parents, paging), envelope `display_name`. Malformed `parent_id` → `null`; malformed `id` → `graph_error`.
- `list_messages(folder="inbox", unread_only=false, limit=20 (1..50), before=None, cursor=None)` — `folder` is a
  well-known name, matched case-insensitively (`inbox, sentitems, drafts, archive, deleteditems, junkemail, outbox,
  msgfolderroot, scheduled` — a subset of Graph's documented well-known folder names) or a validated id. Always
  `$orderby=receivedDateTime desc`; the receivedDateTime clause always leads `$filter`. Paging: `next_cursor` (set
  iff `paginate_page` reports more) is opaque base64url JSON `{v:1, r:<boundary receivedDateTime, UTC, full
  precision; sub-µs digits rounded up>, ids:[ids returned at r, ≤50]}`; the next call sends
  `receivedDateTime le r`, `$top = limit + len(ids)` and drops those ids, so messages sharing the boundary timestamp
  are neither skipped nor repeated. `before` (strictly-before filter, `lt`) and `cursor` are mutually exclusive;
  `unread_only` without either sends `receivedDateTime le now+1d and isRead eq false`. Malformed cursor →
  `invalid_input`. `received` is re-emitted normalised (`_meta.meta_datetime`).
- `get_message(id)` → `/me/messages/{id}` with `Prefer: outlook.body-content-type="text"`; if Graph still returns
  `body.contentType != "text"`, tags are stripped to text with stdlib `html.parser` (script/style/head dropped) before
  sanitising and `body_was_html=true`; envelope `subject,
  from_name, from_address, to, cc, body` (body capped at `BODY_LIMIT`); `has_attachments` only, no attachment data.
- `search_messages(query, limit=20)` → `/me/messages?$search="…"` (no `$filter`/`$orderby`; relevance order).

## Mail mark tool (`mail.mark`, #40, ADR-20261029-mail-mark)
`hoot.tools.mail_mark.mail_mark_tools(deps)` — factory (`require_deps`). One tool, `Kind.WRITE`, `content=False`:
- `mark_read(ids: list[str] 1..50, read: bool = true)` — every id checked with `validate_write_id` (no `/`) and for uniqueness
  **before any request** (else `invalid_input` `ToolError`); then, sequentially, `GraphClient.set_message_read(id, read)`.
  Output `{results: [{id, status: "ok"|"not_found"|"error", error_code: ErrorCode|null}], updated: <ok count>}` in
  input order; ids are the caller's validated ids; no Graph data is returned. 404 → `not_found`; other `GraphError`s →
  `error` + code. `auth_required` on the first id → the usual sign-in `ToolError`; later → that id and all remaining
  ids `error`/`auth_required` without further requests. Annotations: `readOnlyHint=false`, `destructiveHint=false`,
  `idempotentHint=true`, `openWorldHint=true`. One overall deadline per call (`MARK_DEADLINE_S` = 60 s): ids not finished
  when it expires → `error`/`timeout` (no further requests). `error` ≠ unchanged: the outcome is unknown. Logs INFO
  `mark_read changed N message(s)` (count only, never ids). Flag + consent but over-scoped → tool absent, one WARNING.

## Mail move tool (`mail.move`, #58, ADR-20261107-mail-move)
`hoot.tools.mail_move.mail_move_tools(deps)` — factory (`require_deps`, `require_graph`; Microsoft only). One tool,
`Kind.WRITE`, `content=False`:
- `move_messages(ids: list[str] 1..50 unique, folder: str 1..64)` — `folder` must equal (casefold) one of
  `Config.mail_move_folders`, else `ToolError` **before any request**; ids checked by `mail_mark.check_write_ids`
  (strict `validate_write_id` + uniqueness) before any request. Then the configured name is resolved once:
  `GraphClient.get("/me/mailFolders", Query(top=2, select=(id, displayName), display_name=name))`; exactly one
  top-level folder whose `displayName` equals the name (casefold), no nextLink, and an id passing `validate_write_id`,
  else `ToolError` (never created; `auth_required` → sign-in error; any other `GraphError` → fixed
  `folder lookup failed (<error_code>); no message was moved`, never Graph's text, no POST). The published input
  schema lists the configured names as a `folder` `enum` (per-config input model); matching stays casefold.
  Then sequentially
  `GraphClient.move_message(id, folder_id)`.
  Output `{results: [{id, status: ok|not_found|error, error_code, new_id}], moved: <ok count>}` in input order;
  `new_id` (validated) only on `ok`; no other Graph data. Same auth-lost / `MOVE_DEADLINE_S` (60 s) handling as
  `mark_read`. Annotations: `readOnlyHint=false`, `destructiveHint=false`, `idempotentHint=false`,
  `openWorldHint=true`. Description lists the configured folder names. Logs INFO `move_messages moved N message(s)`
  only (no ids, no folder names).

## Calendar tools (`calendar.read`, #9)
`hoot.tools.calendar.calendar_tools(deps)` — factory; `require_deps(deps)` (anything but `ToolDeps` → `TypeError`).
All three are `Kind.READ`, `content=True`, need only `Calendars.Read`.
- `list_events(start, end, limit=25 ≤100)` → `GET /me/calendarView?startDateTime&endDateTime&$top=50&$orderby=start/dateTime
  &$select=id,subject,start,end,isAllDay,location,organizer,showAs,isCancelled,seriesMasterId,type,bodyPreview`,
  following `@odata.nextLink` (≤5 pages) via `GraphClient.paginate_page`; `truncated` = its flag (more events exist).
  Collected items are stable-sorted client-side by parsed `start.dateTime` (safety net; unparseable last).
  Recurring series come back as `occurrence`/`exception` items.
- `get_event(id)` → `GET /me/events/{validate_id(id)}?$select=…,attendees,body,onlineMeeting` with
  `Prefer: outlook.body-content-type="text"`; body capped at `BODY_LIMIT`.
- `search_events(query, start, end, limit)` — Graph has no `$search`/`$filter contains` for events, so it reads the
  calendarView of the range (≤366 days) and filters **client-side** on **subject, location displayName and
  bodyPreview only** (not attendees, organizer or full body). Matching: NFC, format (Cf) chars removed, casefold, on
  both query and fields. Scans at most 100 occurrences (2 pages of 50, earliest first): `scanned` = count,
  `scan_capped` = `paginate_page` truncation (100 items + nextLink pending → true; exactly 100 and no nextLink →
  false), `scanned_until` = normalised local start of the last scanned occurrence when capped (continue from there),
  else null; `truncated` = more matches than `limit`.
- Ranges: ISO 8601 date-time or date (date → local midnight). Naive values get `HOOT_TIMEZONE`: non-existent local
  times (DST gap; detected by UTC round-trip) → `invalid_input`; ambiguous times (DST overlap) use `fold=0` (the earlier,
  pre-transition offset). `validate_range` (tz-aware, start<end, ≤366 days) runs before any request. Responses use
  `Prefer: outlook.timezone="<HOOT_TIMEZONE>"`. All-day events are floating dates that Graph matches against the range
  in that time zone; a `Z` range works but should cover the local day.
- Output metadata (outside the envelope) is validated with `hoot.tools._meta`: items with malformed `id` are dropped
  (list/search) or fail with the fixed `graph_error` (get); malformed `series_master_id` → `null`; `start`/`end`
  `date_time` parsed and re-emitted normalised (naive wall clock, e.g. `2026-10-27T09:00:00`); `time_zone`,
  `show_as`, `type`, attendee `type`/`response` are short printable strings or `null`. Subject, location,
  body/bodyPreview, organizer and attendee names/e-mails, join URL go into ONE `content: Envelope` per response (one
  nonce). Keys: list/search `"<index>.subject|location|body_preview|organizer_name|organizer_email"`; get_event
  `subject`, `location`, `body`, `organizer_name`, `organizer_email`, `join_url`, `attendees.<index>.name|email`.
- Errors: `GraphError` → MCP `ToolError` with the fixed `GraphError.message` (+ request-id); any other exception → the
  fixed `graph_error` message, type name logged only. No Graph bodies.

## Expectations & invariants
- Read tools always registered (return `auth_required` when logged out)
- Write tools absent unless flag AND scope; absent if granted scopes exceed enabled
- The only non-GET request any tool can emit is `PATCH /me/messages/{id}` with body `{"isRead": <bool>}`
- Tool set fixed per process
- Every registered tool's schema validates against fixtures

## Testing
Contract + gating tests; `just test`.

## Amendments
- 2026-11-02 (#42 implementation):
  - `Capability.scopes` is provider-keyed (`Mapping[str, frozenset[str]]`, `scopes_for(provider)`), like
    `Capability.factories` (`factories_for(provider)`); a provider without an entry cannot enable the capability
    (Google `calendar.write`).
  - `scope_key(scope, provider="microsoft")`: Microsoft lower-cases and drops Graph prefixes; Google strips only
    (scope URLs compared exactly). OIDC scopes are dropped from the grant only for Microsoft.
  - `ToolDeps(graph: GraphClient | None, config, google: GoogleClient | None = None)` with `require_graph()` /
    `require_google()` (`TypeError` on wiring bugs) and `aclose()` closing whichever client exists.
  - Google tools: `tools/gmail.py`, `tools/gmail_mark.py`, `tools/gmail_move.py`, `tools/gcal.py` (same tool names and output models).
    `gcal` asks the client for one page of `limit` (list) or 100 (search) events; a pending `nextPageToken` is
    the `truncated` / `scan_capped` signal.
  - `tests/test_google_e2e.py`: env → `build_server` → MCP client → all 8 tools → real `GoogleClient` and write
    guard → fake transport; a Microsoft config reaches only Graph.
- 2026-11-03 (#55): Google calendar tools use Google-only models in `tools/gcal.py` that are strict supersets of
  the Microsoft ones (Microsoft schemas unchanged): inputs `GoogleListEventsIn` / `GoogleSearchEventsIn` /
  `GoogleGetEventIn` add optional `calendar` (alias or id from `Config.google_calendars`; unknown → fixed
  ToolError listing configured labels, input never echoed); outputs `GoogleEventsOut` /
  `GoogleSearchEventsOut` (`events: list[GoogleEventSummary]` with `calendar`, plus
  `calendar_errors: list[{calendar, error: not_found|forbidden}]`) and `GoogleGetEventOut` (`calendar`).
  `list_events`/`search_events` call `GoogleClient.list_events_many` over the selected calendars and merge by
  start (ADR-20261102-google-provider, Amendments). Tool descriptions list the configured labels.
  `make_deps` passes the configured ids to `GoogleClient(calendar_ids=...)`. The schema parity test asserts
  identical mail schemas and superset calendar schemas. `tests/test_google_e2e.py` adds a two-calendar run
  through the real client + guard (fixture `calendar/events_page_secondary.json`).

- 2026-11-07 (#58, ADR-20261107-mail-move): `Capability(..., list_attr=None, list_env=None)` — a write capability
  may require a non-empty `Config` list (`mail.move`: `mail_move_folders` / `HOOT_MAIL_MOVE_FOLDERS`).
  `select_capabilities` order for writes: provider has scopes → flag on → required list non-empty (else one
  WARNING naming the flag and the list variable) → in `enabled_capabilities` → scopes granted (else WARNING) → not
  over-scoped (else WARNING). `mail.move` has Microsoft scopes/factories only. New module `tools/mail_move.py`;
  `mail_mark._check_ids` is now public `check_write_ids` (shared by both write tools).
- 2026-11-07 (#60, ADR-20261107-mail-move Amendments): `mail.move` gains Google scopes `{gmail.modify}` and
  factory `tools/gmail_move.gmail_move_tools` (`require_google`; logs `SEND_WARNING`). The empty-list WARNING now
  applies to both providers. `move_messages` on Google: same name, `MoveMessagesIn`/`MoveResult`/
  `MoveMessagesOut` (per-config `folder` enum), `_resolve_name` before any request, ids by
  `gmail_mark._check_ids` (Gmail hex + unique) before any request, then `GoogleClient.resolve_move_label(name)`
  (`not_found` → fixed "not found exactly once among user labels" ToolError, `auth_required` → sign-in error,
  other → `label lookup failed (<code>)`; nothing moved), then sequential `move_message(id, label_id)`; `new_id`
  = input id; same 60 s budget, auth-lost stop and counts-only INFO log as `mark_read`. `make_deps` passes
  `config.mail_move_folders` as `GoogleClient(move_label_names=...)`. Tests: `tests/tools/test_gmail_move.py`,
  e2e `test_google_move_messages_end_to_end`.

## Exceptions
- Deviations require an ADR update approved by the owner.
