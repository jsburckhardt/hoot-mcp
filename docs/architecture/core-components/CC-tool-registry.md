# CC-tool-registry: MCP server and tool registry

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/server.py`, `src/hoot/tools/**`, `tests/tools/**`
- **Related ADRs:** ADR-20261026-stdio-transport, ADR-20261026-scope-capability-model, ADR-20261026-runtime-stack

## Purpose
The only place tools are defined and registered with the MCP server, gated by capabilities.

## Touch triggers
New work touches this component if it:
- adds/changes a tool, its schema or capability
- changes server startup

## Rules
- MUST register tools only via `build_server(config, granted_scopes)` using `add_tool`
- MUST NOT use import-time `@tool` decorators
- MUST give every tool typed (pydantic) input and output models
- MUST route user content through CC-sanitiser
- MUST NOT write to stdout outside the protocol

## Interfaces
`build_server(config, granted_scopes) -> MCPServer`; `CAPABILITIES` table (capability → flag, scopes, tools).

## Expectations & invariants
- Read tools always registered (return `auth_required` when logged out)
- Write tools absent unless flag AND scope; absent if granted scopes exceed enabled
- Tool set fixed per process
- Every registered tool's schema validates against fixtures

## Testing
Contract + gating tests; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
