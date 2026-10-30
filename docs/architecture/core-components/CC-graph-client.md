# CC-graph-client: Microsoft Graph client

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/graph/**`, `tests/graph/**`
- **Related ADRs:** ADR-20261026-runtime-stack, ADR-20261026-errors-logging, ADR-20261029-mail-mark

## Purpose
Minimal async Graph HTTP layer used by all tools.

## Touch triggers
New work touches this component if it:
- calls a new Graph endpoint
- changes headers, paging, retries or error mapping

## Rules
- MUST only call `https://graph.microsoft.com/v1.0`; follow `@odata.nextLink` only if scheme `https`, same host and `/v1.0/` prefix, with a page cap
- MUST validate resource IDs (strict charset, length) and URL-encode path segments
- MUST build OData params only from typed fields (no raw `$filter`/`$search` passthrough); reject `"` and control chars in search terms
- MUST cap `limit` (max 100 per call) and date ranges (max 366 days)
- MUST set timeouts and bounded retries honouring `Retry-After` (429/503)
- MUST map errors to fixed codes; never echo bodies
- MUST send `Prefer: outlook.timezone` and body-content-type text where relevant
- MUST NOT expose a generic write method: the only non-GET request is `set_message_read` (typed bool body)

## Interfaces
- `GraphClient(token_provider, timezone, transport=None, *, sleep=asyncio.sleep, timeout=10.0, deadline=60.0)` — `timezone` must match `^[A-Za-z0-9_+\-/]{1,64}$`; `deadline` is the overall per-call budget (retries + sleeps + pages) → `timeout`.
- `await GraphClient.get(path, query: Query | None = None, *, body_text=False) -> dict`
- `await GraphClient.paginate(path, query: Query | None = None, limit=100, max_pages=10, *, body_text=False) -> list[dict]`
- `await GraphClient.paginate_page(...same args...) -> tuple[list[dict], bool]` — items plus `truncated`: True when a page
  held more than `limit` items, `limit` was reached with an `@odata.nextLink` pending, `max_pages` ran out with a
  nextLink pending, or a disallowed nextLink stopped paging. Exactly `limit` items with no nextLink → False.
  `paginate` delegates to it and drops the flag.
- `await GraphClient.set_message_read(message_id, is_read: bool) -> None` — `PATCH /me/messages/{validate_id(id)}`
  with JSON body exactly `{"isRead": is_read}` (non-bool → `invalid_input`, no request), `Authorization` only (no
  `Prefer`); response body discarded unread; same deadline and error mapping as GET; 429/503 retried (≤3) **only
  with a `Retry-After` header** (idempotent). ADR-20261029-mail-mark.
- `Query(top, select: tuple[str, ...], orderby, search, start, end, is_read, received_before, received_on_or_before)` — frozen; validated on construction; `Query.from_mapping(d)` rejects unknown keys; rendered to `$top/$select/$orderby/$search/startDateTime/endDateTime/$filter` internally; `$filter` joins `receivedDateTime lt|le <UTC Z>` (first; `received_before` → `lt`, `received_on_or_before` → `le`, mutually exclusive; full precision via `query.utc_iso`: `isoformat`, microseconds kept, `Z`) and `isRead eq …` with `and`. `search` combined with `orderby`/`is_read`/`received_before`/`received_on_or_before` → `invalid_input` (Graph rejects `$search` with `$filter`/`$orderby` on messages). No raw OData strings are accepted.
- `validate_id(s) -> str` (URL-encoded segment), `search_term(s) -> str` (NFC; rejects `"`, `\`, control/format chars; KQL like `from:alice` is allowed because the term is always wrapped in quotes), `validate_range(start, end)` (tz-aware, `start < end`, ≤ 366 days).
- `GraphError(code, request_id)`; HTTP 400 → `invalid_input`, 401 → `auth_required`, 403 → `forbidden`, 404 → `not_found`, 429/503 (after 3 retries) → `throttled`; token-provider failure → `auth_required`.

## Notes
- `validate_id` permits `/` (URL-encoded as `%2F`) because base64 Outlook IDs may contain it. This MUST be checked against real Outlook message/event IDs in #8/#9 before relying on it.

## Expectations & invariants
- No network in tests (httpx2 `MockTransport`)

## Testing
`just test` — mocked transport.

## Exceptions
- Deviations require an ADR update approved by the owner.
