# ADR-20261026-pr-only-delivery: Deliver all changes through PRs; local guard while unprotected

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-scaffold (issue #1)
- **Supersedes:** —

## Context
The repo is private on a free GitHub plan, so branch protection/rulesets are unavailable. The owner must remain the merge authority.

## Decision
We will deliver every change (feature, fix, docs) via a branch and pull request; the owner merges (squash only; merge commits and rebase merges disabled; branches auto-deleted). Until GitHub protection is available (repo goes public or plan upgrade), each working clone installs a local `pre-push` hook that rejects pushes to `main`; `--no-verify` is never used. When protection becomes available: require PR, require `verify` check, block force-push/deletion, linear history.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Upgrade to GitHub Pro | Server-side enforcement | Cost | Owner chose to defer |
| Make public now | Free protection | Premature exposure | Owner wants private first |

## Consequences
- Positive: Owner keeps control of main; history is linear and reviewable.
- Negative / trade-offs: Guard is client-side only; relies on discipline until protection is enabled.
- Follow-ups: Enable branch protection when the repo goes public.

## Related
- Core-components: CC-ci
- ADRs: —

## Amendments
- 2026-10-27 (#32): who merges is now set by risk tier (ADR-20261027-risk-tiered-review); low-tier PRs may be merged by the agent after all gates pass. PR-only delivery is unchanged.
