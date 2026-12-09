# CC-ci: Continuous integration and repo governance

- **Status:** Adopted
- **Type:** cross-cutting concern
- **Owns paths:** `.github/**`, `.gitleaksignore`, `scripts/risk.py`, `scripts/install.sh`, `tests/test_risk.py`, `tests/test_workflows.py`, `REVIEW.md`, `docs/release.md`, `PRIVACY.md` (workflows incl. `release.yml`, `publish-pypi.yml`)
- **Related ADRs:** ADR-20261026-ci-in-devcontainer, ADR-20261026-pr-only-delivery, ADR-20261026-supply-chain-pinning, ADR-20261026-release-telemetry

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
- MUST keep `contents: write` only in `release.yml`'s `release` job, which runs no repo code (no checkout/devcontainer); repo code runs only in the read-only `build` job
- MUST fail `release.yml` unless the tag is normalised PEP 440 `vX.Y.Z[aN|bN|rcN]`, equals `v<pyproject version>`, and its commit is an ancestor of `origin/main`; exactly one sdist and one wheel of that version
- MUST NOT put `${{ … }}` expressions inside `run:` blocks; pass inputs and refs via `env:`
- MUST publish to PyPI only via manual `publish-pypi.yml` (`workflow_dispatch`, from `main`, top-level `permissions: {}`, `environment: pypi`, `id-token: write` only on the `publish` job) using trusted publishing — no tokens — and only the assets of a published GitHub Release, checksum-cross-checked against the `release.yml` build artifact for the tag's commit and checked with `gh attestation verify` (signer workflow `release.yml`) before upload
- MUST attest build provenance (`actions/attest-build-provenance`) for sdist and wheel in `release.yml`'s `release` job, the only other job with `id-token: write` (plus `attestations: write`)
- Tag signing is advisory until tag rulesets exist; the effective gate is limiting write access. Attestations and the `pypi` environment reviewer need the public repo (or a paid plan); follow-ups: tag rulesets, immutable releases
- MUST NOT use third-party release actions; use `gh` with `github.token`
- Agents MUST NOT create or push tags; the owner creates signed tags
- MUST deliver changes via PR; never push to main

## Interfaces
Workflow `ci` / job `verify` (future required status check).

## Expectations & invariants
- CI result equals local `just verify`

## Testing
`tests/test_workflows.py` checks SHA pins, minimal/job-scoped permissions, no expressions in `run:` blocks, inputs via `env:`, the build/release split, the main-ancestry check and tag regex.
Workflow runs on every PR.

## Exceptions
- Changes require an ADR update approved by the owner.

## Amendments
- 2026-12-07 (#44): `scripts/install.sh` installs a tagged release for end users on their host (the documented
  consumer path in `docs/release.md`, scripted): strict tag regex, advisory signed-tag check, `SHA256SUMS -c --strict`,
  hash-enforced `requirements.lock`, wheel `--no-deps`, one prefix per tag, no sudo. Never run inside CI or the
  devcontainer as an install step; `just shellcheck` (in `just verify`) lints it.
- 2026-12-07 (#46): owns `.github/workflows/security.yml` and `.gitleaksignore`. `security.yml`: top-level
  `permissions: {}`; job `scan` `contents: read` only, runs `just security` in the devcontainer; job `report`
  `issues: write` only, runs no repo code (no checkout/devcontainer) and posts only the run URL to the single
  "Weekly security scan findings" issue. `.gitleaksignore` entries must be reviewed synthetic values with a
  reason; a real secret is rotated, never ignored. `tests/test_workflows.py` covers it.
  The scan job summary may contain secret locations (file/line/commit; values redacted by gitleaks `--redact`,
  100%): acceptable while the repo is private; revisit with #45.
