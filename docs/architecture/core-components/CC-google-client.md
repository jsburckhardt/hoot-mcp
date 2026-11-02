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
- MUST only reach `https://gmail.googleapis.com/gmail/v1/users/me/` and `https://www.googleapis.com/calendar/v3/calendars/primary/events`
- MUST expose typed methods only (no generic `get(path)`/`post`); build paths from validated ids
- MUST route every request through `_GoogleWriteGuard` → `check_google_request`: GET to the two prefixes, no body; the only other request is `POST …/users/me/messages/[0-9a-f]{8,32}/modify` (no query) with body exactly `{"removeLabelIds":["UNREAD"]}` or `{"addLabelIds":["UNREAD"]}`; else `WriteGuardError` before sending
- MUST page with `pageToken` strings (`^[A-Za-z0-9_\-]{1,512}$`), never URLs; page caps per call
- MUST cap `maxResults` (mail ≤50, events ≤100 per page), date ranges ≤366 days
- MUST set timeouts, one per-call deadline, ≤3 retries only on 429, 503 or a rate-limit 403 that carry `Retry-After` (see Amendments)
- MUST map errors to fixed `GraphError` codes; never echo bodies; discard the modify response unread
- AST rule (CC-graph-client) extended: HTTP client allowed in `graph/client.py`, `google/client.py`, `google/oauth.py` only; `self._http` calls limited to `get`, `post`, `aclose` here

## Interfaces
`GoogleClient(token_provider, transport=None, *, sleep=asyncio.sleep, timeout=10.0, deadline=60.0)`:
- `list_labels() -> list[dict]`; `get_label(label_id) -> dict`; `get_profile() -> dict`
- `list_message_ids(*, label_ids: tuple[str, ...], q: str | None, max_results: int, page_token: str | None, include_spam_trash: bool) -> tuple[list[str], str | None]`
- `get_message(message_id, *, fmt: Literal["metadata", "full"]) -> dict` (metadata headers fixed: From, Subject, To, Cc, Date)
- `get_messages_metadata(ids: Sequence[str], concurrency: int = 4) -> list[dict | GraphError]` (input order)
- `list_events(*, time_min: datetime, time_max: datetime, time_zone: str, q: str | None, max_results: int, max_pages: int) -> tuple[list[dict], bool]` (truncated flag)
- `get_event(event_id, *, time_zone: str) -> dict`
- `set_message_unread(message_id, unread: bool) -> None` (the only write)
- `aclose()`; `check_google_request(method, url, body: bytes) -> None`
- `validation`: `message_id`, `label_id`, `event_id`, `page_token`, `gmail_query` (reuses `search_term` rules), `rfc3339(dt)`, `before_epoch(dt)`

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

## Exceptions
- Deviations require an ADR update approved by the owner.
