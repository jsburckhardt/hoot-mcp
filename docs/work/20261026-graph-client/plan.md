Status: done

# Plan — #4 feat(graph): minimal Microsoft Graph client

| AC | Task | Evidence |
|---|---|---|
| AC-1 | Add `httpx2==2.16.0` pinned runtime dep (`uv add`) | `pyproject.toml`, `uv.lock`; `uv lock --check` |
| AC-2 | `GraphClient(token_provider, timezone, transport)`; base `https://graph.microsoft.com/v1.0`; `get`, `paginate(limit<=100, max_pages=10)` | `tests/graph/test_client.py` |
| AC-3 | Headers `Authorization: Bearer`, `Prefer: outlook.timezone` (+ optional body-content-type text); 10s timeout | `test_get_sends_auth_prefer_and_base_url`, `test_timeout_is_10s` |
| AC-4 | Retries ≤3 on 429/503 honouring `Retry-After` (cap 30s, injectable sleep) | `test_retry_*` |
| AC-5 | nextLink allowlist (https, graph host, `/v1.0/`) + page cap | `test_next_link_allowlist`, `test_paginate_*` |
| AC-6 | `validate_id`, `search_term` | `tests/graph/test_validation.py` |
| AC-7 | `GraphError(code, request_id)` fixed codes, no bodies/tokens | `test_error_mapping_never_echoes_body` |
| AC-8 | `hoot.logging` redaction filter + setup forcing httpx2/httpcore2/msal to WARNING | `tests/test_logging.py` |
| AC-9 | Client never logs URLs or tokens | `test_client_never_logs_urls_or_tokens` |

Waves: single wave (small, interdependent modules).
