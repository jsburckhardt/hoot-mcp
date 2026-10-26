# ADR-20261026-stdio-transport: stdio transport only

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
MCP clients like Hermes launch local servers as subprocesses over stdio. HTTP transports add listening sockets, auth and CORS concerns.

## Decision
We will expose the server only over **stdio** (`hoot serve`). stdout is reserved exclusively for MCP protocol frames; all logs and diagnostics go to stderr. No network listener is opened.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Streamable HTTP | Remote/multi-client | Needs its own auth; open port | Not needed for a personal local tool |
| SSE | Legacy | Deprecated | — |

## Consequences
- Positive: No inbound attack surface.
- Negative / trade-offs: Single client per process.
- Follow-ups: Revisit only via new ADR.

## Related
- Core-components: CC-cli, CC-tool-registry
- ADRs: ADR-20261026-runtime-stack
