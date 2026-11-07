# CC-google-client: Gmail + Google Calendar HTTP client

- **Status:** Accepted
- **Type:** component
- **Owns paths:** `src/hoot/google/**` (package; `oauth.py` and `loopback.py` belong to CC-google-auth), `src/hoot/google/__init__.py`, `src/hoot/google/client.py`, `src/hoot/google/validation.py`, `tests/google/client/**`, `tests/google/__init__.py`
- **Related ADRs:** ADR-20261102-google-provider, ADR-20261026-errors-logging, ADR-20261029-mail-mark

## Purpose
Minimal async, typed, guarded client for the few Gmail v1 and Calendar v3 endpoints the tools need.

## Touch triggers
New work touches this component if it:
- calls a new Google endpoint or parameter
- changes paging, retries, error mapping, id rules or the write guard

## Rules
- MUST only reach `https://gmail.googleapis.com/gmail/v1/users/me/` and `https://www.googleapis.com/calendar/v3/calendars/{id}/events` for the configured calendar ids (`calendar_ids`, from `HOOT_GOOGLE_CALENDARS`; default `primary`), each percent-encoded exactly once (`quote(id, safe='')`)
- MUST expose typed methods only (no generic `get(path)`/`post`); build paths from validated ids
- MUST route every request through `_GoogleWriteGuard` → `check_google_request`: GET to the two prefixes, no body; the only other request is `POST …/users/me/messages/[0-9a-f]{8,32}/modify` (no query) with body exactly `{"removeLabelIds":["UNREAD"]}` or `{"addLabelIds":["UNREAD"]}`, or (#60) `{"addLabelIds":["<id>"],"removeLabelIds":["INBOX"]}` for a non-system label id this client resolved from its configured move names; else `WriteGuardError` before sending
- MUST page with `pageToken` strings (`^[A-Za-z0-9_\-]{1,512}$`), never URLs; page caps per call
- MUST cap `maxResults` (mail ≤50, events ≤100 per page), date ranges ≤366 days
- MUST set timeouts, one per-call deadline, ≤3 retries only on 429, 503 or a rate-limit 403 that carry `Retry-After` (see Amendments)
- MUST map errors to fixed `GraphError` codes; never echo bodies; discard the modify response unread
- AST rule (CC-graph-client) extended: HTTP client allowed in `graph/client.py`, `google/client.py`, `google/oauth.py` only; `self._http` calls limited to `get`, `post`, `aclose` here

## Interfaces
`GoogleClient(token_provider, transport=None, *, sleep=asyncio.sleep, timeout=10.0, deadline=60.0, calendar_ids=("primary",))` (1–10 distinct valid ids, else `invalid_input`):
- `list_labels() -> list[dict]`; `get_label(label_id) -> dict`; `get_profile() -> dict`
- `list_message_ids(*, label_ids: tuple[str, ...], q: str | None, max_results: int, page_token: str | None, include_spam_trash: bool) -> tuple[list[str], str | None]`
- `get_message(message_id, *, fmt: Literal["metadata", "full"]) -> dict` (metadata headers fixed: From, Subject, To, Cc, Date)
- `get_messages_metadata(ids: Sequence[str], concurrency: int = 4) -> list[dict | GraphError]` (input order)
- `list_events(*, time_min: datetime, time_max: datetime, time_zone: str, q: str | None, max_results: int, max_pages: int, calendar_id: str = "primary") -> tuple[list[dict], bool]` (truncated flag)
- `list_events_many(calendar_ids: Sequence[str], *, time_min, time_max, time_zone, q, max_results, max_pages, concurrency=4) -> list[tuple[list[dict], bool] | GraphError]` (input order; ONE overall deadline; per-calendar errors returned)
- `get_event(event_id, *, time_zone: str, calendar_id: str = "primary") -> dict`
- `events_url(calendar_id) -> str` (validated, encoded once); unconfigured `calendar_id` → `invalid_input` before any request
- `set_message_unread(message_id, unread: bool) -> None` (mark write)
- `resolve_move_label(name) -> str`, `move_message(message_id, label_id) -> None` (move write, #60; constructor `move_label_names: Sequence[str] = ()`)
- `aclose()`; `check_google_request(method, url, body: bytes, calendars: frozenset[str] = frozenset({"primary"}), move_labels: frozenset[str] = frozenset()) -> None`
- `validation`: `message_id`, `label_id`, `event_id`, `calendar_id` (`hoot.config.CALENDAR_ID_RE`), `page_token`, `gmail_query` (reuses `search_term` rules), `rfc3339(dt)`, `before_epoch(dt)`

## Expectations & invariants
- No network in tests (`httpx2.MockTransport`)
- The only non-GET request constructible is the modify POST above

## Testing
`just test` — mocked transport; guard table tests; property tests on id validators.

## Amendments
- 2026-11-02 (#42 implementation): retries happen only on 429, 503, or a 403 whose reason is a rate limit, and
  only when the response carries `Retry-After` (≤3 times, also for the modify POST). Other 5xx are not retried
  and map to `graph_error`; a throttle without `Retry-After` maps to `throttled` at once. Narrower than the
  original "429/5xx" wording: no blind retries of a write and no guessed back-off.
- 2026-11-02 (#42 review round 1): response bodies are capped at 10 MiB by `CappedTransport`
  (`hoot.graph.limits`, shared with `GraphClient`): a larger declared Content-Length is refused before
  reading, otherwise the body stream stops once more than 10 MiB (on the wire) has arrived → `graph_error`.
  `get_labels(ids)` fetches label details under ONE overall
  deadline and returns per-label errors; `list_folders` skips `not_found` (label deleted meanwhile) and
  raises any other error. Calendar descriptions are truncated (8 × `BODY_LIMIT` chars) before
  `html_to_text`.
- 2026-11-03 (#55): configured calendars. The guard's calendar routes are
  `/calendar/v3/calendars/{id}/events[/{eventId}]` where the raw `{id}` segment must be
  `([A-Za-z0-9._-]|%[0-9A-F]{2})+`, decode (strict UTF-8) to an id in the client's allowlist, and equal
  `quote(id, safe='')` byte for byte (rejects double encoding, `%2F`, lowercase or needless escapes, raw
  `@`/`+`, unconfigured ids and `primary` when not configured). Other Google paths still reject any `%`.
  `list_events_many` added for the multi-calendar tools (ADR-20261102-google-provider, Amendments).
- 2026-11-07 (#60, ADR-20261107-mail-move Amendments): `GoogleClient(move_label_names=...)` (validated like
  `HOOT_MAIL_MOVE_FOLDERS`); `resolve_move_label(name)` — `invalid_input` without a request unless `name` is
  configured (ignoring case); lists labels; exactly one `type == "user"` label with that name (ignoring case),
  non-system id, else `not_found`; the id is added to the client-held set the guard reads.
  `move_message(id, label_id)` — `invalid_input` without a request unless `label_id` is in that set; POSTs
  `move_body(label_id)` to `MODIFY_URL_RE`; retries like the mark POST. `check_google_request` gains
  `move_labels` (default empty → move bodies rejected); `MOVE_BODY_RE`, `SYSTEM_LABEL_IDS`,
  `is_system_label_id`, `move_body` exported from `client.py`. Tests: `tests/google/client/test_move.py`.

## Exceptions
- Deviations require an ADR update approved by the owner.
