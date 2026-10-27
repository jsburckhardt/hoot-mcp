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
We will review by risk tier, defined in `REVIEW.md` and computed from changed paths by `just risk`
(the change sets the tier, not the author; highest path wins; unknown → medium):
- **Low** (work docs, overview/CC docs, README, llms.txt, tests/fixtures only): the agent merges after all gates are
  green, and reports it in the next status digest.
- **Medium** (tool logic, anything unlisted): the owner approves from the PR summary and look-here lines and merges.
- **High** (auth, registry/gating, server, sanitiser, logging, Graph client/validation, config, deps, CI,
  devcontainer, justfile, scripts, ADRs, AGENTS.md, REVIEW.md): the owner reviews the diff and merges.
All tiers keep PR-only delivery, signed commits, `just verify`, and fresh-context review. An agent approval never
substitutes for the owner's. Tokens, scopes, write capabilities and new runtime dependencies are always high.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Owner merges everything | Maximum control | Owner is the bottleneck | Status quo problem |
| Agent merges all green PRs | Fastest | Security-critical code without human eyes | Too risky for mailbox access |
| Tier by author | Simple | Ignores what changed | Change sets the risk |

## Consequences
- Positive: owner time goes to the code that guards the mailbox; docs/tests flow without waiting.
- Negative / trade-offs: low-tier changes land without human review (mitigated: reversible, gated, reported).
- Follow-ups: when public, add CODEOWNERS + branch protection requiring the owner on high-tier paths.

## Related
- Core-components: CC-ci
- ADRs: ADR-20261026-pr-only-delivery
