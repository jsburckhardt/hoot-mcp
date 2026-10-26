# ADR-20261026-ci-in-devcontainer: CI runs `just verify` inside the devcontainer with least privilege

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-scaffold (issue #1)
- **Supersedes:** —

## Context
CI must give the same verdict as local runs and must not leak credentials to dependency code.

## Decision
We will run CI with `devcontainers/ci` executing `just verify` in the same devcontainer, on pull requests and pushes to `main`. The workflow has `permissions: contents: read`, `persist-credentials: false` on checkout, a 20-minute timeout and per-ref concurrency cancellation. No secrets are available to CI for v1.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| setup-python + uv on runner | Faster | Diverges from local env | Breaks local == CI |
| Default token permissions | Less config | Over-privileged | Least privilege |

## Consequences
- Positive: Deterministic, equal local/CI results; token not readable by build steps.
- Negative / trade-offs: Slower CI (container build ~1 min).
- Follow-ups: Release workflow (#12) gets its own ADR-scoped permissions (id-token for PyPI).

## Related
- Core-components: CC-ci
- ADRs: ADR-20261026-devcontainer-only-execution, ADR-20261026-justfile-command-surface
