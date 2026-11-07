# Architecture Decision Records

| ID | Title | Status | Date |
|---|---|---|---|
| [ADR-20261026-devcontainer-only-execution](ADR-20261026-devcontainer-only-execution.md) | All project code runs inside the devcontainer | Accepted | 2026-10-26 |
| [ADR-20261026-justfile-command-surface](ADR-20261026-justfile-command-surface.md) | The justfile is the only command surface | Accepted | 2026-10-26 |
| [ADR-20261026-python-uv-toolchain](ADR-20261026-python-uv-toolchain.md) | Python 3.12 with uv, hatchling, ruff, mypy strict and pytest | Accepted | 2026-10-26 |
| [ADR-20261026-supply-chain-pinning](ADR-20261026-supply-chain-pinning.md) | Pin everything and update deliberately | Accepted | 2026-10-26 |
| [ADR-20261026-ci-in-devcontainer](ADR-20261026-ci-in-devcontainer.md) | CI runs `just verify` inside the devcontainer with least privilege | Accepted | 2026-10-26 |
| [ADR-20261026-pr-only-delivery](ADR-20261026-pr-only-delivery.md) | Deliver all changes through PRs; local guard while unprotected | Accepted | 2026-10-26 |
| [ADR-20261026-license-mit](ADR-20261026-license-mit.md) | License under MIT | Accepted | 2026-10-26 |
| [ADR-20261026-runtime-stack](ADR-20261026-runtime-stack.md) | Runtime stack: official mcp (MCPServer), msal, httpx2, keyring | Accepted | 2026-10-26 |
| [ADR-20261026-stdio-transport](ADR-20261026-stdio-transport.md) | stdio transport only | Accepted | 2026-10-26 |
| [ADR-20261026-auth-token-storage](ADR-20261026-auth-token-storage.md) | Bring-your-own app, device code flow, tokens in OS keyring | Accepted | 2026-10-26 |
| [ADR-20261026-scope-capability-model](ADR-20261026-scope-capability-model.md) | Least-privilege scopes and capability-gated tools | Accepted | 2026-10-26 |
| [ADR-20261026-untrusted-content](ADR-20261026-untrusted-content.md) | Treat mail and calendar content as untrusted data | Accepted | 2026-10-26 |
| [ADR-20261026-errors-logging](ADR-20261026-errors-logging.md) | Errors and logging never leak secrets or content | Accepted | 2026-10-26 |
| [ADR-20261026-release-telemetry](ADR-20261026-release-telemetry.md) | SemVer releases via PyPI trusted publishing; no telemetry | Accepted | 2026-10-26 |
| [ADR-20261027-risk-tiered-review](ADR-20261027-risk-tiered-review.md) | Risk-tiered review and merge | Accepted | 2026-10-27 |
| [ADR-20261028-multi-account](ADR-20261028-multi-account.md) | Named accounts, one server instance per account | Accepted | 2026-10-28 |
| [ADR-20261029-mail-mark](ADR-20261029-mail-mark.md) | Opt-in `mark_read` via `Mail.ReadWrite` | Accepted | 2026-10-29 |
| [ADR-20261102-google-provider](ADR-20261102-google-provider.md) | Google (Gmail + Calendar) as a second provider per server | Accepted | 2026-11-02 |
| [ADR-20261102-google-oauth](ADR-20261102-google-oauth.md) | Google sign-in via loopback + PKCE on httpx2, tokens in keyring | Accepted | 2026-11-02 |
| [ADR-20261107-mail-move](ADR-20261107-mail-move.md) | Opt-in `move_messages` to owner-configured folders | Accepted | 2026-11-07 |
