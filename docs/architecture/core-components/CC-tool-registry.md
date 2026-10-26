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
  (write, `HOOT_ALLOW_CALENDAR_WRITE`). `mail.read` factory: `hoot.tools.mail.mail_tools`. Tests monkeypatch
  `hoot.tools.registry.CAPABILITIES` / `hoot.tools.registry.enabled_capabilities`; there are no test-only parameters.
- `hoot.tools.scope_key(scope)`: strip, lower-case, then drop `https://graph.microsoft.com/` and
  `00000003-0000-0000-c000-000000000000/` prefixes.
- `hoot.tools.select_capabilities(config, granted_scopes)`: iterates the table; reads always; a write capability iff
  it is in `enabled_capabilities(config)` (never in v1) AND its flag is true AND its scopes ⊆ granted AND granted ⊆
  enabled scopes + `offline_access`. OIDC scopes `openid`, `profile`, `email`, `offline_access` are ignored for the
  over-scope check (ADR-20261026-scope-capability-model, Amendments).

- `hoot.tools.deps.ToolDeps(graph: GraphClient, config: Config)` — what factories receive in production;
  `make_deps(config)` builds one `GraphClient(token_provider=auth.get_access_token(config) (silent only),
  timezone=config.timezone)`. `hoot serve` passes `make_deps(config)` to `run_stdio`. Factories given anything
  other than `ToolDeps` (e.g. `deps=None` in `python -m hoot.server`) return no tools.
- Tool errors: handlers catch `GraphError` and raise `mcp` `ToolError` with the fixed message
  (`auth_required` → ``Not signed in: run `hoot login` ``; others → `GraphError.message`). Graph bodies never reach the client.

## Tools
All `mail.read` (kind READ, scope `Mail.Read`, `content=True`). One nonce per response; every user-content string
(subject, sender/recipient names+addresses, preview, body, folder names) is only in the `content: Envelope`
field; ids/dates/booleans/counts are top-level. List envelope keys are `"<index>.<field>"`.
- `list_folders(include_children=false)` → `/me/mailFolders` (+ one level `/childFolders` for up to 20 parents);
  `folders[{id, parent_id, unread_count, total_count, child_count}]`, envelope `display_name`.
- `list_messages(folder="inbox", unread_only=false, limit=20 (1..50), before=None)` — `folder` is a well-known name
  (`inbox, sentitems, drafts, archive, deleteditems, junkemail`) or a validated id. Paging: pass `next_before`
  (receivedDateTime of the last item, set when `limit` items returned) as `before` → `$filter=receivedDateTime lt …`.
  `$orderby=receivedDateTime desc` except for `unread_only` without `before` (Graph needs `$orderby` props to lead `$filter`).
  Messages sharing the boundary timestamp may be skipped.
- `get_message(id)` → `/me/messages/{id}` with `Prefer: outlook.body-content-type="text"`; envelope `subject,
  from_name, from_address, to, cc, body` (body capped at `BODY_LIMIT`); `has_attachments` only, no attachment data.
- `search_messages(query, limit=20)` → `/me/messages?$search="…"` (no `$filter`/`$orderby`; relevance order).

## Expectations & invariants
- Read tools always registered (return `auth_required` when logged out)
- Write tools absent unless flag AND scope; absent if granted scopes exceed enabled
- Tool set fixed per process
- Every registered tool's schema validates against fixtures

## Testing
Contract + gating tests; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
