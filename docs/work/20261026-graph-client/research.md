Status: done

# Research — #4 Minimal Microsoft Graph client

Classification: `issue` (implements CC-graph-client within existing ADRs; no new decisions).

## Findings (inside devcontainer, 2026-10-26)
- `httpx2==2.16.0` mirrors httpx: `AsyncClient(transport=, timeout=, follow_redirects=, trust_env=)`, `MockTransport`, `AsyncBaseTransport`, `TimeoutException`, `HTTPError`, `URL`. `uv add` pulls `httpcore2`, `anyio`, `idna`, `certifi`, `truststore` etc. (all already transitive deps of `mcp` per ADR runtime-stack).
- `httpx2` logs every request URL (incl. query string) at INFO on logger `httpx2` → must be forced to WARNING (ADR errors-logging).
- Passing `params={}` to httpx2 *replaces* an existing URL query; must pass `None` when following `@odata.nextLink`.
- No pytest-asyncio in dev deps; tests drive coroutines with `asyncio.run` (no new dev dependency).
