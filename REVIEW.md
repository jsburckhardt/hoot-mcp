# REVIEW.md — how changes are reviewed

Goal: the least human time per change without more reverts. The **change sets the tier, not the
author**. The authoritative tier is computed by CI's **Review tier** step (job summary, `risk-tier: …`),
which runs the classifier **from the base branch** on the runner — a PR cannot change how it is classified —
and is never self-reported. `just risk` is the local preview. Any reviewer can raise a tier; nobody lowers it.
Exact rules live in `scripts/risk.py` (tested in `tests/test_risk.py`); this file explains them.

## Gates every PR passes (all tiers)
1. `just verify` green in the devcontainer and in CI.
2. Fresh-context agent review; every finding fixed or answered with a reason; ≤2 rounds.
3. Signed commits by the maintainer identity; Conventional Commit title; one issue → one PR.
4. PR template filled, including the escalation checklist.

## Tiers
| Tier | What | Human approval | Who merges |
|---|---|---|---|
| **Low** | Only: `docs/work/**`, `docs/architecture/overview.md`, `README.md`, **new** test files/fixtures (not security tests) | None | Agent — only if CI's `risk-tier: low`, gates green, and no box in the escalation checklist is ticked |
| **Medium** | `src/hoot/tools/{mail,calendar,_meta}.py`, `src/hoot/graph/query.py`, modified/deleted ordinary tests, any unlisted path | Owner approves from the summary + look-here lines | Owner |
| **High** | All other `src/hoot/**` (incl. new modules, `cli.py`, `auth/`, registry, server, sanitiser, logging, Graph client/validation, config, deps/base), `tests/auth/**`, `tests/content/**`, `conftest.py`/`fakes.py`, injection/leak fixtures, guard tests (`test_llms_txt`, `test_risk`, `test_logging`, `test_no_telemetry`, `test_server`, `test_record_fixture`), CC docs, ADRs, `llms.txt`, `AGENTS.md`, `REVIEW.md`, `SECURITY.md`, `.gitignore`, `.python-version`, `pyproject.toml`, `uv.lock`, `justfile`, `scripts/**`, `.github/**`, `.devcontainer/**` | Owner reviews the diff | Owner |

Always **high**, regardless of path (classifier enforces; checklist declares):
- any deletion outside `docs/work/`, mode change, symlink or submodule;
- added product-code lines mentioning scopes, write verbs (POST/PATCH/PUT/DELETE), tokens, keyring, secrets or
  `HOOT_ALLOW_*`; new runtime dependency; new Graph scope or write capability;
- any change that removes a test or relaxes an assertion.

An empty diff is an error, not low. Renames count as delete + add, so moving a high file anywhere is high.

## Rules
- An agent approval never counts as the owner's. Agents never merge medium/high.
- Docs that agents read as instructions (CC docs, `llms.txt`, `AGENTS.md`, `REVIEW.md`) are high: an agent
  cannot rewrite its own rules.
- Low-tier merges are reversible (`git revert` of the squash commit) and listed in the status digest with any
  test files added. The owner samples agent-merged PRs weekly; anything surprising moves its path up a tier.
- Keep PRs small and avoid long stacks (≤2 open stacked PRs).
- Until branch protection is available (repo public), these rules are enforced by process, CI output and the
  local pre-push guard; then add CODEOWNERS + required owner review on high-tier paths.

## Recurring findings → check, not comment
When review flags the same class twice, fix it at the source (test, lint rule, CC rule) and list it here.

| Class | Enforced by |
|---|---|
| User content outside the Envelope | `build_server` content/Envelope check; tool tests |
| Values echoed in errors | `from None` + leak tests in config/auth/graph |
| Unmapped modules / stale `llms.txt` / work index | `tests/test_llms_txt.py` |
| Raw OData passthrough | typed `Query`; `invalid_input` on dicts |
| URLs/tokens in logs | `RedactionFilter` on all root handlers; quiet HTTP loggers |
| Status columns going stale | work-index test (no status column) |
| Review tier self-reported / gamed | `scripts/risk.py` run in CI; `tests/test_risk.py` |
| Personal data in fixtures (recorded or hand-written) | fixture guard in `tests/test_record_fixture.py` over every text file in `tests/fixtures/` and `tests/**/fakes.py` literals; recorder scrubs in-process (CC-fixtures) |
