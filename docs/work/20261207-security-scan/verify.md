Status: done

# #46 Verify

Devcontainer: `uv sync --locked -q && just verify` → `1960 passed`, build OK (green).

| AC | Evidence |
|----|----------|
| AC-1 | `tests/test_workflows.py::test_security_scan_and_report_split` (top `permissions: {}`, scan `{contents: read}`, report `{issues: write}` + `if: failure()`), SHA-pin and run-block tests include `security.yml` — pass |
| AC-2 | `just security` ran all 4 scanners and wrote `dist/security-report.md`; exit 1 on the pip-audit finding. A failed/empty `uv export` now records FAIL instead of auditing nothing (gate checked with `false`/empty-file stand-ins) |
| AC-3 | gitleaks 8.30.1 in the devcontainer (`gitleaks version`), pinned by version + sha256 in the Dockerfile |
| AC-4 | `report` job: `issues: write` only, no checkout/devcontainer, body is run URL only (workflow + test) |
| AC-5 | ADR/CC-ci/docs updated in the diff (CC-ci also notes the redacted job summary, revisit with #45) |
| AC-6 | `just verify` green (above) |

`just security` results: pip-audit **FAIL**, ruff S **pass**, gitleaks **pass**, zizmor **pass**.
pip-audit finding: `opentelemetry-api 1.45.1` CVE-2026-126360 (fix 1.45.2), transitive via `mcp` 2.3.0.
Out of scope for #46 — follow-up dependency PR. The first scheduled run will open the
"Weekly security scan findings" issue until that is fixed.
