# CC-tool-registry: MCP server and tool registry

- **Status:** Accepted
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
- MUST route user content through CC-sanitiser: `content=True` specs carry an `Envelope`-typed output field built by `hoot.content.envelope`
- MUST set `extra="forbid"` on input models; `ToolSpec.kind` MUST equal its capability's kind
- MUST NOT write to stdout outside the protocol

## Interfaces
- `hoot.server.build_server(config, granted_scopes: frozenset[str], deps=None) -> MCPServer` — the only
  registration point. Constructs `MCPServer(name="hoot")` (no `log_level`: mcp 2.3.0 calls
  `logging.basicConfig` in `__init__`), re-applies `RedactionFilter` to every root handler, then for each selected
  capability validates every spec and calls `add_tool(spec.as_function(), name=, description=, structured_output=True)`.
  Per spec, build raises `ValueError` if: `spec.capability != cap.name`; `spec.kind != cap.kind`; `spec.content` and
  the output model has no `hoot.content.Envelope`-typed field; the input model is not `extra="forbid"`; duplicate name.
  The registered argument model is re-derived with `extra="forbid"` (published input schema has
  `additionalProperties: false`; unknown keys are rejected). Afterwards `server.add_tool` raises `RuntimeError`.
- `hoot.server.run_stdio(config, granted_scopes, deps=None)` — `setup_logging(config.log_level)` first, then
  `run_stdio_async()`. `python -m hoot.server` is a thin **test-only** entry (no granted scopes). The production
  entry is `hoot serve` (CLI): it reads granted scopes from auth (none when signed out; a missing
  `HOOT_CLIENT_ID` is a configuration error) and calls `run_stdio`.
- `hoot.tools.ToolSpec(name, description, input_model, output_model, handler, capability, kind: Kind, content=False)`
  — pydantic in/out models; `handler: async (input_model) -> output_model`. `as_function()` exposes input fields as
  top-level keyword parameters so MCP input/output JSON schemas come from the models.
- `hoot.tools.Capability(name, kind: Kind.READ|WRITE, scopes, config_attr=None, factories=())`; `flag` is a property
  derived from `config_attr` (`HOOT_<CONFIG_ATTR>`); factory = `Callable[[deps], Sequence[ToolSpec]]`.
- `hoot.tools.CAPABILITIES`: read-only `MappingProxyType` — `mail.read`, `calendar.read` (read), `calendar.write`
  (write, `HOOT_ALLOW_CALENDAR_WRITE`). v1 has no factories (tools land in #8/#9). Tests monkeypatch
  `hoot.tools.registry.CAPABILITIES` / `hoot.tools.registry.enabled_capabilities`; there are no test-only parameters.
- `hoot.tools.scope_key(scope)`: strip, lower-case, then drop `https://graph.microsoft.com/` and
  `00000003-0000-0000-c000-000000000000/` prefixes.
- `hoot.tools.select_capabilities(config, granted_scopes)`: iterates the table; reads always; a write capability iff
  it is in `enabled_capabilities(config)` (never in v1) AND its flag is true AND its scopes ⊆ granted AND granted ⊆
  enabled scopes + `offline_access`. OIDC scopes `openid`, `profile`, `email`, `offline_access` are ignored for the
  over-scope check (ADR-20261026-scope-capability-model, Amendments).

## Expectations & invariants
- Read tools always registered (return `auth_required` when logged out)
- Write tools absent unless flag AND scope; absent if granted scopes exceed enabled
- Tool set fixed per process
- Every registered tool's schema validates against fixtures

## Testing
Contract + gating tests; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
