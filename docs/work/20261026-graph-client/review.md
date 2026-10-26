Status: done

# Review findings — #4 Graph client

| # | Finding | Resolution |
|---|---------|------------|
| 1 | Free-form params allowed raw OData passthrough | Added frozen `Query` dataclass (`src/hoot/graph/query.py`); `get`/`paginate` accept only `Query`; fields validated (`top` 1–100, `select` per-field `[A-Za-z0-9_/]{1,64}` and joined `[A-Za-z0-9_,/]`, `orderby` `field [asc|desc]`, `search` via `search_term` with quotes added internally, `start`/`end`, `is_read`); `from_mapping` rejects unknown keys; mappings passed to the client → `invalid_input`. |
| 2 | No date-range validator | `validate_range(start, end)`: tz-aware, `start < end`, ≤ 366 days; used by `Query`; tests added. |
| 3 | Root logger set to HOOT_LOG_LEVEL | Root stays WARNING; `hoot` logger gets HOOT_LOG_LEVEL; `httpx2`, `httpcore2`, `msal`, `mcp`, `asyncio` pinned WARNING. |
| 4 | Redaction only on our handler | `RedactionFilter` attached to every root handler (incl. pre-existing) and any `hoot` handlers; test asserts redacted text from the real handler stream. |
| 5 | Weak timezone check | `^[A-Za-z0-9_+\-/]{1,64}$`. |
| 6 | Token fetched once; provider errors leaked | Token fetched per attempt inside retry loop; provider exceptions → `GraphError("auth_required") from None`. |
| 7 | No overall deadline | `deadline` (default 60s, injectable) via `asyncio.timeout` around `get`/`paginate` → `timeout`. |
| 8 | search_term normalisation | NFC first; backslash rejected; KQL documented as allowed. |
| 9 | IDs with `/` | Note in CC-graph-client: validate against real Outlook IDs in #8/#9. |
| 10 | Redaction over/under-matching | `code` only in `[?&]code=` or JSON `"code": "…"`; added `client_secret`, `client_info`, `session_state`; Authorization value redacted to end of line/quote. Plain "error code: 404" untouched. |
| 11 | Test gaps | Added: Retry-After HTTP-date (past/future), negative, nan/inf; nextLink uppercase host (allowed — same host), `%2e%2e`, `/v1.0` without slash, trailing-dot host; raising token provider; non-ASCII tz; non-dict items; 503 exhaustion; deadline. |
| 12 | 400 mapping / docs | 400 → `invalid_input`; CC-graph-client Interfaces now document actual signatures. |

All findings applied.
