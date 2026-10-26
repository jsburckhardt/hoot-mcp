# Research — #2 Runtime architecture

Classification: `architecture_decision` + `core_component`.

## Findings
- `mcp` 2.3.0: FastMCP renamed `MCPServer`; supports `add_tool`/`remove_tool`; depends on `httpx2` (pydantic fork of httpx, async, has `MockTransport`) and `opentelemetry-api` (no-op without SDK).
- `msal` 1.39.0 depends on `requests` (sync).
- Adding `httpx` would duplicate httpx2 → use httpx2 (0 added packages).
- Graph: `/me/messages?$search="..."` supported (from/subject/body, ≤1000 results, sorted by sent date). `calendarView` expands recurrences; start/end interpreted by their offset, not by `Prefer: outlook.timezone`. Calendar `$search` is not supported → search_events = bounded calendarView + subject/location/body-preview match.
- Calendar least-privilege: `Calendars.ReadBasic` exists but omits body/attendees → `Calendars.Read`.
- Keyring: host has gnome-keyring on D-Bus; containers fall back to `fail.Keyring` → fail closed.

## Evidence (uv tree, python:3.12 container, 2026-10-26)
```
├── keyring v25.7.0 (jaraco-classes, jaraco-context, jaraco-functools, jeepney, secretstorage)
├── mcp v2.3.0 (anyio, httpx2 v2.16.0, jsonschema, mcp-types, opentelemetry-api v1.45.1,
│              pydantic v2.14.1, pyjwt[crypto], python-multipart, sse-starlette, starlette,
│              typing-extensions, typing-inspection, uvicorn)
└── msal v1.39.0 (cryptography, pyjwt[crypto], requests v2.34.2)
httpx2 v2.16.0 → anyio, httpcore2, h11, idna, truststore (source: github.com/pydantic/httpx2)
`from mcp.server.fastmcp import FastMCP` → ModuleNotFoundError (renamed MCPServer, has add_tool/remove_tool)
```
Exact counts re-measured and recorded in `uv.lock` when deps are added (#3+).

## Risks
- httpx2 is younger than httpx (mitigated: maintained by pydantic, already required by mcp).
- Prompt injection can only be mitigated, not prevented.
