# ADR-20261026-release-telemetry: SemVer releases via PyPI trusted publishing; no telemetry

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
Consumers (Hermes) must run audited, immutable versions. `mcp` depends on `opentelemetry-api`, which is a no-op without an SDK/exporter.

## Decision
We will:
- Tag releases `vMAJOR.MINOR.PATCH` (signed tags); Hermes pins an exact version.
- Build sdist+wheel in CI on tags; publish to PyPI as `hoot-mcp` via **trusted publishing (OIDC)**, gated by a manual environment approval — no stored PyPI tokens.
- Wheels declare compatible ranges (`>=tested,<next major`); each release also publishes a hash-pinned `requirements.lock` (exported from `uv.lock`) and docs install with `uv tool install hoot-mcp==X.Y.Z --constraints requirements.lock` for exact, audited deps.
- Ship **no telemetry**: never install an OpenTelemetry SDK/exporter; a test asserts `opentelemetry.sdk` is not importable and no OTel exporter entry points are installed.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| API token secret | Simple | Long-lived secret | OIDC is safer |
| Auto-publish on merge | Fast | No human gate | Owner decides releases |

## Consequences
- Positive: Immutable, attributable releases.
- Negative / trade-offs: Release requires PyPI trusted publisher setup by owner.
- Follow-ups: #12 release workflow; #7 telemetry test.

## Related
- Core-components: CC-ci, CC-dependencies
- ADRs: ADR-20261026-supply-chain-pinning
