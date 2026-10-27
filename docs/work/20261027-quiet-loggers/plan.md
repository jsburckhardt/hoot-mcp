Status: done

# #31 Quiet HTTP loggers in build_server + live verification record
Research folded in: live smoke test (in-process `build_server`, no `run_stdio`) showed httpx2 INFO lines with full Graph URLs (incl. `$search` terms, ids) because mcp's `MCPServer.__init__` runs `basicConfig(INFO)` and only `setup_logging` pinned httpx2.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | `quiet_third_party()` called by `build_server` too | `tests/test_server_logging.py` |
| AC-2 | Test: no URL/term/token in logs without setup_logging | negative check: removing the call fails both tests |
| AC-3 | Live verification record | `implementation.md` |
