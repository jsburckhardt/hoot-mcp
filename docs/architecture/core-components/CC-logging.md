# CC-logging: Logging and redaction

- **Status:** Adopted
- **Type:** cross-cutting concern
- **Owns paths:** `src/hoot/logging.py`, `tests/test_logging.py`
- **Related ADRs:** ADR-20261026-errors-logging, ADR-20261026-stdio-transport

## Purpose
Single place that configures logging so no token, secret, URL or mail/calendar content reaches any log output, and stdout stays protocol-only.

## Touch triggers
New work touches this component if it:
- adds a logger, handler or log statement that could carry request/response data
- adds a third-party library that logs
- changes redaction patterns or `HOOT_LOG_LEVEL` handling

## Rules
- MUST log to stderr only; never stdout
- MUST call `setup_logging()` once at process start (CLI / server entry point) before any Graph or MSAL call
- MUST keep the root logger at WARNING; only the `hoot` logger follows `HOOT_LOG_LEVEL`
- MUST hold `httpx2`, `httpcore2`, `msal`, `mcp`, `asyncio` at WARNING
- MUST attach `RedactionFilter` to every root handler
- MUST NOT log full URLs, search terms, message/event content or token material

## Interfaces
`setup_logging(level: str) -> None`, `RedactionFilter`, `redact(text: str) -> str`, `REDACTED`.

## Expectations & invariants
- Redaction applies to message, args and exception text
- `error code: 404`-style text is not over-redacted

## Testing
`tests/test_logging.py` (reads the real handler stream) — `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
