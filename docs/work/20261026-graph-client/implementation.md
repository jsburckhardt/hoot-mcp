Status: done

# Implementation — #4

Files: `pyproject.toml`, `uv.lock`, `src/hoot/graph/{__init__,client,errors,validation}.py`, `src/hoot/logging.py`, `tests/graph/{test_client,test_validation}.py`, `tests/test_logging.py`.

Notes:
- `get`/`paginate` take a pre-validated path; `_check_path` additionally rejects `?`, `#`, `\\`, `.`/`..` segments, `%2e`, non-printable ASCII (query strings only via `params`).
- `paginate` returns `list[dict]` of `value` items, truncated to `limit`; disallowed nextLink stops paging (logged without the URL).
- Retry-After supports seconds and HTTP-date; missing/invalid → 1s; capped at 30s. 4 attempts max (1 + 3 retries).
- Transport errors → `graph_error`, timeouts → `timeout`; exceptions raised `from None` so no chained httpx2 message (contains URL).
- `request-id` sanitised to `[A-Za-z0-9-]`, max 64 chars.
- `setup_logging()` honours `HOOT_LOG_LEVEL` (default WARNING), stderr only, idempotent.
- Fixed during implementation: empty params dict dropped nextLink query strings (now `None`).
