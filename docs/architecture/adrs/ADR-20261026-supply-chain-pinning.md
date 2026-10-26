# ADR-20261026-supply-chain-pinning: Pin everything and update deliberately

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-scaffold (issue #1)
- **Supersedes:** —

## Context
hoot-mcp will hold access to personal mail and calendar; a compromised dependency or action is the most likely attack path.

## Decision
We will: pin direct dependencies to exact versions and commit `uv.lock` (checked by `uv lock --check` in `verify`; installs use `--locked`); pin GitHub Actions by full commit SHA with the tag in a comment; pin the devcontainer base image by digest; keep devcontainer features to official `devcontainers/*` and owner-controlled `jsburckhardt/*` on major tags; have Dependabot propose weekly updates (actions, uv, docker) that go through normal PR review. No `curl | sh` installers. No telemetry.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Version ranges | Auto security fixes | Silent changes | Not auditable |
| Digest-pin features too | Fully reproducible | Painful to maintain | Revisit if a feature is compromised |
| Manual updates only | Full control | Updates forgotten | Dependabot PRs still require owner merge |

## Consequences
- Positive: Every dependency change is a reviewable diff.
- Negative / trade-offs: Build backend `hatchling` runs in isolated build env outside `uv.lock` hash checking (accepted; revisit at release in #12).
- Follow-ups: Assert no OpenTelemetry SDK/exporter installed once `mcp` is added (#7).

## Related
- Core-components: CC-dependencies, CC-ci
- ADRs: ADR-20261026-ci-in-devcontainer
