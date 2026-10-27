# CC-ci: Continuous integration and repo governance

- **Status:** Adopted
- **Type:** cross-cutting concern
- **Owns paths:** `.github/**`, `scripts/risk.py`, `tests/test_risk.py`, `REVIEW.md`
- **Related ADRs:** ADR-20261026-ci-in-devcontainer, ADR-20261026-pr-only-delivery, ADR-20261026-supply-chain-pinning

## Purpose
Gives an independent, least-privilege verdict on every PR and guards the PR-only delivery model.

## Touch triggers
New work touches this component if it:
- adds or edits a workflow
- changes token permissions, triggers or secrets
- changes merge/branch policy

## Rules
- MUST compute the review tier in CI from the BASE branch's `scripts/risk.py` on the runner (never the PR's copy) and follow REVIEW.md for who approves/merges;
  agents merge only when CI says `risk-tier: low` and the escalation checklist is clear
- MUST keep `actions/checkout` `fetch-depth: 0` (the classifier needs the merge-base)
- MUST keep the PR template sections (tier, look-here, testing, revert)
- MUST pin actions by full commit SHA
- MUST default to `permissions: contents: read`; elevate per job only with an ADR
- MUST use `persist-credentials: false` on checkout
- MUST run `just verify` in the devcontainer
- MUST NOT expose secrets to PR workflows
- MUST deliver changes via PR; never push to main

## Interfaces
Workflow `ci` / job `verify` (future required status check).

## Expectations & invariants
- CI result equals local `just verify`

## Testing
Workflow runs on every PR.

## Exceptions
- Changes require an ADR update approved by the owner.
