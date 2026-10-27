Status: done

# #32 Risk-tiered review
Research folded in: Anthropic's Claude Code review post — verification before PR, fresh-context review, round caps (already in place); missing: risk tiers set by the change, PR template with risk/testing/revert, recurring findings → checks.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | ADR-20261027-risk-tiered-review (+ pr-only-delivery amendment) | files |
| AC-2 | REVIEW.md | file |
| AC-3 | scripts/risk.py + `just risk` + tests/test_risk.py | tests |
| AC-4 | .github/pull_request_template.md | file |
| AC-5 | AGENTS.md, llms.txt, CC-ci; `just verify` | verify.md |
