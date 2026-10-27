# ADR-20261027-risk-tiered-review: Risk-tiered review and merge

- **Status:** Accepted
- **Date:** 2026-10-27
- **Work item:** docs/work/20261027-review-tiers (issue #32)
- **Supersedes:** — (narrows ADR-20261026-pr-only-delivery: "the owner merges")

## Context
Every PR waited for the owner regardless of risk, making the owner the bottleneck while agent
verification and fresh-context review already ran on every change. Inspired by
https://claude.dev/blog/solving-code-review-at-anthropic/.

## Decision
We will review by risk tier, defined in `REVIEW.md` and computed by `scripts/risk.py`, which CI runs **from the
base branch** on the runner, outside the PR-controlled devcontainer (`risk-tier: …` in the job summary) — a PR
cannot alter its own classification, and the tier is never self-reported. The change sets
the tier, not the author; highest wins; fail-safe defaults:
- **Low** (only `docs/work/**`, `docs/architecture/overview.md`, `README.md`, newly added non-security tests/fixtures):
  the agent may merge after all gates pass and CI says `low`, and reports it in the next status digest.
- **Medium** (the tool-logic modules `tools/{mail,calendar,_meta}.py`, `graph/query.py`, modified ordinary tests,
  unlisted non-`src` paths): the owner approves from the PR summary and look-here lines and merges.
- **High** (every other `src/hoot/**` path including new modules, security tests and fixtures, CC docs, ADRs,
  `llms.txt`, `AGENTS.md`, `REVIEW.md`, `SECURITY.md`, `.gitignore`, deps, CI, devcontainer, justfile, scripts;
  any deletion outside `docs/work`, mode change, symlink/submodule; added src lines touching scopes, write verbs,
  tokens, keyring or `HOOT_ALLOW_*`): the owner reviews the diff and merges.
Agent-instruction documents are high so an agent cannot rewrite its own rules. All tiers keep PR-only delivery,
signed commits, `just verify`, and fresh-context review. An agent approval never substitutes for the owner's.
An empty diff is an error, never low.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Owner merges everything | Maximum control | Owner is the bottleneck | Status quo problem |
| Agent merges all green PRs | Fastest | Security-critical code without human eyes | Too risky for mailbox access |
| Tier by author | Simple | Ignores what changed | Change sets the risk |

## Consequences
- Positive: owner time goes to the code that guards the mailbox; docs/tests flow without waiting.
- Negative / trade-offs: low-tier changes land without human review (mitigated: reversible, gated, reported).
- Follow-ups: when public, add CODEOWNERS + branch protection requiring the owner on high-tier paths; owner samples
  agent-merged PRs weekly and promotes paths that surprise.

## Related
- Core-components: CC-ci
- ADRs: ADR-20261026-pr-only-delivery
