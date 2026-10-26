Status: done

# Review — #7

## Round 1
Findings applied (commit `fix(server): address review round 1`):
1. Removed test-only `capabilities`/`enabled` kwargs; tests monkeypatch `registry.CAPABILITIES`/`enabled_capabilities`. `ToolSpec.kind` checked against capability kind at build.
2. Scope normalisation: strip + lower, then drop Graph URL and GUID resource prefixes; tests for upper-case/fully-qualified/GUID.
3. `CAPABILITIES` is a `MappingProxyType`; `add_tool` raises `RuntimeError` after build.
4. mcp 2.3.0 `MCPServer.__init__` always calls `configure_logging(log_level)` → `logging.basicConfig` (RichHandler on stderr; no-op when root already has handlers). `run_stdio_async` configures no logging. `log_level` is no longer passed; `build_server` re-applies `RedactionFilter` to every root handler (tested).
5/6. stdio subprocess test writes all requests at once, asserts every stdout line is JSON-RPC 2.0 and ids == {1,2}; reads are bounded by a 30 s deadline. stdin EOF is sent only after both responses because mcp 2.3.0 cancels in-flight requests on EOF (pure `communicate(input=...)` was flaky).
7. Typed `hoot.content.Envelope`; `ToolSpec.content`; build rejects content specs without an Envelope field; contract test checks the envelope schema requires `untrusted`+`notice`.
8. Input models `extra="forbid"` (enforced at build); registered arg model re-derived with forbid so schema has `additionalProperties: false`; negative check uses an unknown key.
9. Telemetry child: env without `HOOT_*`, builds server and lists tools with socket connect patched to raise.
10. `select_capabilities(config, granted_scopes)` iterates the table only; `flag` derived from `config_attr`.
11. `python -m hoot.server` documented as test-only; `hoot serve` (#6) is production.
12. CC-tool-registry, CC-sanitiser, ADR Amendment, llms.txt updated.

## Round 2
No blockers/majors. Applied optional hardening: pin-assumption comment on private mcp API use; `remove_tool` also locked after build; `as_function` uses `get_default(call_default_factory=True)`. `hoot serve` wired in CLI (reads granted scopes; none when signed out).
