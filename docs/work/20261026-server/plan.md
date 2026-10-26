Status: done

# Plan — #7

| AC | Description | Task | Evidence |
|---|---|---|---|
| AC-1 | `mcp==2.3.0` pinned | `uv add mcp==2.3.0` | pyproject.toml, uv.lock |
| AC-2 | `build_server` only registration point via `add_tool`, no decorators | server.py | tests/tools/test_registry.py |
| AC-3 | Reads always; writes iff enabled + flag + scope, not over-scoped | tools/registry.py | `test_write_gating`, `test_v1_enabled_capabilities_keep_write_inert` |
| AC-4 | `ToolSpec` with pydantic in/out; v1 registers no tools | tools/base.py | `test_v1_server_has_no_tools`, `test_table_shape` |
| AC-5 | Schema contract: every tool has in/out schema; fixtures validate | tests | tests/tools/test_schema_contract.py |
| AC-6 | Content outputs use envelope | fake read tool | `test_call_via_client_uses_envelope` |
| AC-7 | `run_stdio` sets up logging first; stdout is protocol only | server.py | tests/test_server.py |
| AC-8 | No telemetry | tests | tests/test_no_telemetry.py |
| AC-9 | Docs current | CC-tool-registry, llms.txt, AGENTS.md | test_llms_txt |

Single wave; no ADR change needed (CC Interfaces updated as built).
