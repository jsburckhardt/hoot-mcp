Status: done

# Implementation — #7

- `src/hoot/tools/base.py`: `ToolSpec` (+ `as_function()` building a keyword signature from the input model), `ToolFactory`, `Deps`.
- `src/hoot/tools/registry.py`: `Capability`, `Kind`, `CAPABILITIES`, `select_capabilities`.
- `src/hoot/server.py`: `build_server`, `run_stdio`, `python -m hoot.server` entry.
- Tests: `tests/tools/{fakes,test_registry,test_schema_contract}.py`, `tests/test_server.py` (subprocess stdio:
  initialize + tools/list, stdout has only JSON-RPC, logs on stderr), `tests/test_no_telemetry.py`.
- `mcp==2.3.0` added (pulls `opentelemetry-api`, `jsonschema`, starlette/uvicorn transitively).

## Deviations
- `build_server` has keyword-only `capabilities`/`enabled` overrides (tests only) because `calendar.write` is inert in v1.
- Over-scope check ignores `openid`/`profile`/`email` and compares case-insensitively.
- `python -m hoot.server` passes no granted scopes until #6 wires `hoot serve`.

## Verification
`just lint`, `just type-check`, `just test` (320 passed) in devcontainer; `git diff --check` on host.
