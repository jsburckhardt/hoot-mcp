# Plan — #2 Runtime architecture

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | ADR runtime-stack (with measured dep counts, FastMCP vs MCPServer, httpx vs httpx2 vs SDK) | file + index |
| AC-2 | ADR stdio-transport | file + index |
| AC-3 | ADR auth-token-storage | file + index |
| AC-4 | ADR scope-capability-model (incl. v2 calendar write) | file + index |
| AC-5 | ADR untrusted-content | file + index |
| AC-6 | ADR release-telemetry | file + index |
| AC-7 | ADR errors-logging | file + index |
| AC-8 | CCs: config, auth, graph-client, tool-registry, sanitiser, cli with owned paths | files + index |

Docs only; single wave; `just verify` must stay green.
Issue #2 listed ADR/CC numbering "1..7"; files use the dated slug convention instead.
