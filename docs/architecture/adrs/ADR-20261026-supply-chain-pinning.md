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

## Amendments
- 2026-12-07 (#46): weekly security scan. Pinning makes every version deliberate; it does not tell us when a
  pinned version turns out to be vulnerable. Two complementary controls:
  - **Dependabot** (unchanged) *proposes* weekly version bumps (uv, actions, docker) as normal PRs.
  - **`.github/workflows/security.yml`** *detects* problems in what is pinned today: Monday 18:00 UTC + manual
    dispatch, job `scan` (`contents: read`) runs `just security` in the devcontainer: `pip-audit` on the
    hash-pinned export of `uv.lock` incl. dev deps (OSV/PyPI advisories), ruff `S` (bandit rules) on `src`,
    `gitleaks` over full git history (binary pinned by version + sha256 in the Dockerfile; reviewed false
    positives in `.gitleaksignore`, one reason each), `zizmor --offline` on workflows. Output goes to the job
    summary only. On failure, job `report` (`issues: write` only, no checkout/repo code) opens or comments on
    one issue "Weekly security scan findings" with the run link — never scanner output. A finding is fixed
    by a normal PR (often accepting a Dependabot bump).
  - Not in `just verify`: the scanners need network, are slower, and a new advisory must not block unrelated PRs.
  - `pip-audit` and `zizmor` are exact-pinned dev deps; actionlint skipped (zizmor covers workflow security).
  - When the repo goes public (#45): enable CodeQL (Python) and GitHub secret scanning + push protection;
    keep the weekly scan for deps and workflows.
- 2026-12-09 (#45): devcontainer features are now **pinned by digest** (`<id>@sha256:<digest>`; the devcontainer CLI
  rejects `<id>:<tag>@sha256:…`), digests resolved from the previous tags (`common-utils:2`, `uv:1`, `just:1`,
  `github-cli:1`) with `docker buildx imagetools inspect`. This replaces "features on major tags" and the "Digest-pin features too"
  alternative rejected above: the repo goes public and the image builds CI's environment. Dependabot's
  `devcontainers` ecosystem proposes digest/version bumps weekly like the other ecosystems.
