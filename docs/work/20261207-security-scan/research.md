Status: done

# #46 Research

Issue: weekly + manual security workflow (dependency vulns, SAST, secrets, workflow misconfig), results in the
job summary, one tracking issue on findings, least privilege, SHA-pinned actions; document how it fits with
Dependabot (ADR supply-chain-pinning amendment).

Constraints: CI runs repo code only in the devcontainer via `just` (ADR ci-in-devcontainer, justfile-command-surface);
everything pinned (ADR supply-chain-pinning); CC-ci rules (SHA pins, `persist-credentials: false`, no `${{ }}` in
`run:`, job-scoped elevation); `tests/test_workflows.py` line-scans workflows.

Findings:
- ruff already selects `S` repo-wide in `just lint`; the security recipe re-runs `ruff check --select S src` so the
  report shows SAST explicitly. No bandit dependency needed. CodeQL needs a public repo (or GHAS) → #45.
- `pip-audit 2.10.1`: `--strict --require-hashes --disable-pip -r <file>` valid; audits a `uv export` of the lock
  (hashes included). One run over the full export (runtime + dev) instead of two — superset, one network pass.
- `gitleaks 8.30.1` (latest release): `gitleaks git` subcommand; release `gitleaks_8.30.1_checksums.txt` fetched
  with `gh release download` on the host: linux_x64 `551f6fc8…70eb`, linux_arm64 `e4a487ee…b080`; the Dockerfile
  verifies with `sha256sum -c --strict` (build passed). Fingerprint ignores go in `.gitleaksignore`.
- `zizmor 1.33.1` (PyPI, Rust wheel, no deps): `--offline` works without a token.
- pip-audit queries the PyPI/OSV advisory API: a dev-time CI network call, not product telemetry. `test_no_telemetry`
  checks for OTel SDK/exporters only; new dev deps add none (verify green).

Dependency measurement (`uv.lock` packages 56 → 78, +22):
- `zizmor`: 1 package, 0 transitive.
- `pip-audit`: 1 + 20 transitive: boolean-py cachecontrol cyclonedx-python-lib defusedxml filelock
  license-expression markdown-it-py mdurl msgpack packageurl-python pip pip-api pip-requirements-parser
  platformdirs pyparsing py-serializable rich sortedcontainers tomli tomli-w. Dev-only; not in `requirements.lock`.

First real run of the scanners (before fixes):
- pip-audit: 1 finding — `opentelemetry-api 1.45.1` (runtime, via `mcp 2.3.0`) CVE-2026-126360, fixed in 1.45.2.
- ruff S: clean. zizmor: no findings (7 suppressed by its default persona).
- gitleaks: 5 `generic-api-key` hits in history, all synthetic test values (see `.gitleaksignore`).
