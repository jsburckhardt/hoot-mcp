# ADR-20261026-justfile-command-surface: The justfile is the only command surface

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-scaffold (issue #1)
- **Supersedes:** —

## Context
Humans, agents and CI need one consistent way to invoke project tasks; raw commands in docs drift.

## Decision
We will define every project command as a root `justfile` recipe (`setup, run, test, lint, format, format-check, type-check, build, verify-focused, verify`). Docs, CI and agents reference recipe names only. `just verify` is the full quality gate and must pass before review and in CI.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Makefile | Ubiquitous | Tab/phony quirks, weaker args | Owner standard is just |
| uv scripts / tox / nox | Python-native | Extra deps; not language-agnostic | Adds dependencies |
| Raw commands in README | No tooling | Drift, inconsistency | Not enforceable |

## Consequences
- Positive: Single entry point; CI == local.
- Negative / trade-offs: just must be present (provided by devcontainer feature).
- Follow-ups: —

## Related
- Core-components: CC-dev-environment, CC-ci
- ADRs: —

## Amendments
- 2026-12-07 (#44): recipe `shellcheck` added (lints shell scripts) and run by `verify`. No `install` recipe:
  `scripts/install.sh` is for end users on their host, not run from the devcontainer.
- 2026-12-07 (#46): recipe `security` (pip-audit, ruff `S`, gitleaks, zizmor; report in
  `dist/security-report.md`, non-zero on any finding). Not part of `verify` (needs network); run weekly by
  `security.yml` (ADR supply-chain-pinning amendment).
