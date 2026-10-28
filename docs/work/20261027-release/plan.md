Status: done

# #12 Release pipeline
Research folded in (research.md skipped: constraints given by ADR-20261026-release-telemetry; free private repo → no environment approvals).

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | Version 0.1.0 single-sourced in pyproject; `__version__` via importlib.metadata | tests/test_version.py, tests/test_cli.py |
| AC-2 | CHANGELOG.md (Keep a Changelog) 0.1.0 | file |
| AC-3 | `just export-lock` (hashed requirements.lock) | lock contains `--hash` |
| AC-4 | release.yml: tag==version, verify in devcontainer, build, lock, SHA256SUMS, `gh release create`, artifacts | tests/test_workflows.py |
| AC-5 | publish-pypi.yml: manual, published-release guard, checksum verify, trusted publishing | tests/test_workflows.py |
| AC-6 | docs/release.md | file |
| AC-7 | ADR amendment, CC-ci rules | files |
