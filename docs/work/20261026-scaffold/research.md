# Research — #1 Scaffold repo

Classification: `issue` (tooling only; stack decisions are recorded in #2 ADRs).

## Findings (measured 2026-10-26 in a throwaway `uv:python3.12` container)
| Package | Version | Transitive packages |
|---|---|---|
| mcp (official SDK) | 2.3.0 | 27 |
| fastmcp (standalone) | 4.1.4 | 59 |
| msgraph-sdk + azure-identity | 1.65.0 | 40 |
| httpx | 0.28.1 | 7 |
| msal | 1.39.0 | 9 |
| keyring | 25.7.0 | 10 |
| mcp + httpx + msal + keyring | – | 42 |

- **mcp 2.x renamed built-in FastMCP to `MCPServer`** (`mcp.server.mcpserver`).
  It exposes `add_tool`/`remove_tool`, so the registry can gate registration. Input for ADR-1.
- mcp 2.x depends on `opentelemetry-api`. Without an SDK/exporter installed it is a
  no-op (no data leaves the process). ADR-6 must state this and a test should assert
  no OTel SDK is installed.
- msgraph-sdk adds ~33 packages over httpx for a handful of GET calls → httpx (ADR-1).
- Keyring: the host has `gnome-keyring-daemon` active on the user D-Bus session, so
  the Secret Service backend is viable for Hermes on this machine. Inside a bare
  container the backend is `fail.Keyring` → hoot must fail closed (ADR-3).

## Constraints
- Code runs only in the devcontainer; CI uses the same devcontainer (`devcontainers/ci`).
- Free private repo: no branch protection; local pre-push hook guards `main`.
- Dependencies pinned (exact versions in pyproject dev group + `uv.lock`; `uv lock --check` in verify).

## Open questions
- License: MIT assumed — owner to confirm.
