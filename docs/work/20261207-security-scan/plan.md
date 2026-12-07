Status: done

# #46 Plan

Owner decisions (recorded):
1. One workflow `.github/workflows/security.yml`: weekly cron (Mon 18:00 UTC) + `workflow_dispatch`; top-level
   `permissions: {}`; `scan` job `contents: read`; actions pinned by SHA (same as `ci.yml`); checkout
   `persist-credentials: false`; timeouts.
2. Scanners run in the devcontainer via new `just security` (not in `just verify`: network, slow, must not block
   unrelated PRs): pip-audit (exact-pinned dev dep) on the hash-pinned lock export; ruff `S` on `src` (no bandit);
   gitleaks (Dockerfile, version + sha256 pinned) over full history; zizmor (exact-pinned dev dep) `--offline`;
   actionlint skipped. All scanners run, report to `dist/security-report.md` → job summary, exit non-zero on any finding.
3. `report` job: `needs: scan`, on failure for schedule/dispatch, only `issues: write`, no checkout/repo code;
   comments on or creates the open issue titled exactly "Weekly security scan findings" with the run URL only.
4. Docs: ADR supply-chain-pinning amendment (Dependabot proposes, scan detects; CodeQL + secret scanning when public, #45),
   ADR justfile-command-surface, CC-ci, CC-dev-environment, CC-dependencies, llms.txt, README, CHANGELOG, threat model T7.

Own decisions: false positives via `.gitleaksignore` fingerprints (exact commit:file:rule:line, one reason each)
rather than path/regex allowlists in `.gitleaks.toml` — narrower. pip-audit runs once over runtime + dev.
The opentelemetry-api finding is reported, not fixed here (runtime bump = separate high-tier PR / Dependabot).

| AC | Criterion | Evidence |
|---|---|---|
| AC-1 | `security.yml` weekly + dispatch, `permissions: {}`, job-scoped perms, SHA pins | `tests/test_workflows.py` (`test_security_scan_and_report_split`, pin/run-block tests include it) |
| AC-2 | `just security` runs 4 scanners, writes report, fails on findings | real run in devcontainer (verify.md) |
| AC-3 | gitleaks pinned by version + sha256 | Dockerfile; rebuild with `--remove-existing-container` |
| AC-4 | Tracking issue job least-privilege, run URL only | workflow + test |
| AC-5 | ADR/CC/docs updated | diff |
| AC-6 | `just verify` green | verify tail |
