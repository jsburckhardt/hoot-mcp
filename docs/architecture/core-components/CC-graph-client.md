# CC-graph-client: Microsoft Graph client

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/graph/**`, `tests/graph/**`
- **Related ADRs:** ADR-20261026-runtime-stack, ADR-20261026-errors-logging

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

## Interfaces
`GraphClient.get(path, params) -> dict`, `GraphClient.paginate(path, params, limit)`, `GraphError(code, request_id)`.

## Expectations & invariants
- No network in tests (httpx2 `MockTransport`)

## Testing
`just test` — mocked transport.

## Exceptions
- Deviations require an ADR update approved by the owner.
