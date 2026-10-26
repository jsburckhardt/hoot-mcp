Status: done

# Research — #7 stdio MCP server and capability-gated tool registry

## Inputs
ADRs runtime-stack, stdio-transport, scope-capability-model, untrusted-content, release-telemetry, errors-logging;
CCs tool-registry, sanitiser, logging, config.

## mcp 2.3.0 API findings
- `from mcp.server.mcpserver import MCPServer`; `add_tool(fn, name, title, description, annotations, icons, meta,
  structured_output)` and `remove_tool(name)`. Schemas are derived from `inspect.signature(fn, eval_str=True)`
  (honours `__signature__`) and the return annotation; `structured_output=True` yields `outputSchema`.
- `run_stdio_async()` serves the low-level server over `stdio_server()`; `list_tools()` is async.
- `mcp.client.Client(server)` connects in-process (memory streams) — used for call tests.
- mcp depends on `opentelemetry-api` (no SDK, no exporters): spans are no-op unless an SDK is installed.
  `jsonschema` is a transitive dependency (used in tests only).

## Constraints / risks
- stdout belongs to protocol: logging only via `setup_logging` (stderr).
- `calendar.write` inert in v1 (`enabled_capabilities`), so gating must be proven with test-only specs and an
  `enabled` override.
- MSAL returns `openid`/`profile` and possibly fully-qualified scopes — must not count as over-consent.
