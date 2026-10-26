# ADR-20261026-errors-logging: Errors and logging never leak secrets or content

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
Exceptions from MSAL/HTTP can embed tokens, auth codes, URLs with query strings or response bodies with mail content.

## Decision
We will:
- Log only to stderr, default level WARNING (`HOOT_LOG_LEVEL`), never message/event content.
- Pass every log record through a redaction filter (Bearer tokens, JWT-shaped strings, `access_token`/`refresh_token`/`code` params, `Authorization` headers).
- Force `httpx2`, `httpcore2` and `msal` loggers to WARNING regardless of `HOOT_LOG_LEVEL`; never log full URLs (they can contain search terms).
- Map failures to a small set of fixed, user-safe tool errors (`auth_required` incl. MSAL `invalid_grant`/`interaction_required`, `forbidden`, `not_found`, `throttled`, `timeout`, `graph_error`, `invalid_input`) with the Graph `request-id` for correlation; raw response bodies are never echoed.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Pass Graph errors through | Debuggable | Leaks content/tokens | Unsafe |

## Consequences
- Positive: Safe to share logs in issues.
- Negative / trade-offs: Less detail when debugging; use request-id.
- Follow-ups: Redaction tests (#4, #10).

## Related
- Core-components: CC-graph-client, CC-auth
- ADRs: ADR-20261026-untrusted-content
