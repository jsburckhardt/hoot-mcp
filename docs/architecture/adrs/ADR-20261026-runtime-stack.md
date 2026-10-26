# ADR-20261026-runtime-stack: Runtime stack: official mcp (MCPServer), msal, httpx2, keyring

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
hoot-mcp must stay small and auditable. Measured on 2026-10-26 (uv, Python 3.12, transitive package counts):

| Package | Version | Transitive pkgs | Notes |
|---|---|---|---|
| mcp (official) | 2.3.0 | 27 | Built-in FastMCP renamed `MCPServer`; depends on `httpx2`, `opentelemetry-api` |
| fastmcp (standalone) | 4.1.4 | 59 | Superset features we don't need |
| msgraph-sdk + azure-identity | 1.65.0 | 40 | Kiota + azure-core stack |
| httpx | 0.28.1 | 7 | Would be a *second* async HTTP lib next to httpx2 |
| httpx2 | 2.16.0 | already in mcp | pydantic-maintained httpx fork, async, `MockTransport` |
| msal | 1.39.0 | 9 | Pulls `requests` (sync) |
| keyring | 25.7.0 | 10 | Secret Service backend on Linux |
| **mcp + msal + keyring** | – | **~40** | Graph via httpx2 adds **0** packages |


## Decision
We will use:
- **`mcp` 2.x** official SDK with its `MCPServer` high-level API. Tools are registered imperatively via `add_tool` from one registry (no import-time decorators), so capability gating is centralised.
- **`msal`** for Microsoft identity (device code flow).
- **`httpx2`** (already a transitive dependency of `mcp`) as the async HTTP client for Graph, declared as an explicit pinned direct dependency. No Graph SDK.
- **`keyring`** for OS credential storage.
- `pydantic` (via mcp) for tool input/output models.
Any further runtime dependency requires an ADR update.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Standalone `fastmcp` | Rich features, test client | +32 packages, faster-moving API, single maintainer | Not needed |
| `msgraph-sdk` | Typed full Graph surface | +33 packages, generated code hard to audit | We call ~8 endpoints |
| `httpx` | Most familiar | Duplicates httpx2 | No extra package wins |
| `requests` (via msal) | Already present | Sync only; blocks event loop | Async server; MSAL's own sync calls are isolated via `asyncio.to_thread` (auth ADR) |
| `mcp` 1.x (`FastMCP`) | Stable docs | Maintenance line only | 2.x is current |

## Consequences
- Positive: ~40 packages total, none added for Graph; one HTTP client in our code.
- Negative / trade-offs: Tied to mcp 2.x API; httpx2 is newer than httpx (pydantic-maintained).
- Follow-ups: Test asserting no OTel SDK/exporter installed (#7). Re-measure counts at each release.

## Related
- Core-components: CC-graph-client, CC-tool-registry, CC-auth
- ADRs: ADR-20261026-supply-chain-pinning, ADR-20261026-python-uv-toolchain
