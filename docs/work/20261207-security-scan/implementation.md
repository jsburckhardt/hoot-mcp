Status: done

# #46 Implementation

Changed:
- `.github/workflows/security.yml` (new): `scan` (contents: read, devcontainer `just security`, report → job
  summary) + `report` (issues: write only, no repo code; comment/create "Weekly security scan findings" with run URL).
- `justfile`: `security` recipe (pip-audit, ruff S, gitleaks, zizmor; all run; `dist/security-report.md`; exit 1 on any).
- `.devcontainer/Dockerfile`: gitleaks 8.30.1 tarball, sha256-verified (amd64/arm64).
- `pyproject.toml` / `uv.lock`: dev deps `pip-audit==2.10.1`, `zizmor==1.33.1`.
- `.gitleaksignore` (new): 5 reviewed synthetic test values in history, one reason each.
- `tests/test_workflows.py`: security.yml in pin/run-block/permission tests + `test_security_scan_and_report_split`.
- Docs: ADR supply-chain-pinning + justfile-command-surface amendments, CC-ci (owns `.gitleaksignore`),
  CC-dev-environment, CC-dependencies, llms.txt, README, CHANGELOG, threat model T7, work index row.

Results (devcontainer): `just verify` green (1960 passed, build OK). `just security`:
- pip-audit: **FAIL** — `opentelemetry-api 1.45.1` CVE-2026-126360 (fix 1.45.2). Real finding, left for a
  separate runtime-dep PR / Dependabot; the first scheduled run will open the tracking issue.
- ruff S: pass. gitleaks: pass (88 commits, after `.gitleaksignore`). zizmor offline: no findings (7 suppressed).

Existing workflows: zizmor reported nothing, so no changes to ci/release/publish-pypi.

## AGENTS.md edits for orchestrator
None required. Optional, under "Pipeline" or hard rule 3: "`just security` (network) runs the security scanners;
it is not part of `just verify`."
