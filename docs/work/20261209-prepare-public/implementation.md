Status: done

# #45 Implementation

Changed:
- AC-1: `src/hoot/config.py` `FLAGS_HINT`; appended to the over-scope warning in `src/hoot/auth/core.py` (`status`)
  and `src/hoot/google/oauth.py` (`status`); test `tests/google/gauth/test_refresh.py::test_status_over_scope_warns`;
  README "Scopes" bullet.
- AC-2: `src/hoot/cli.py` `_cmd_logout` → `(default account)`; `tests/auth/test_accounts.py`.
- AC-3: README "Marking mail as read": Microsoft ids with `/` rejected (`invalid_input`, whole call) by
  `check_write_ids`; Gmail ids are hex.
- AC-4: `PRIVACY.md`; links in README "Security" and `llms.txt`; owned by CC-ci.
- AC-5: `.devcontainer/devcontainer.json` features `<id>@sha256:…`; `.github/dependabot.yml` `devcontainers`;
  ADR supply-chain-pinning amendment; CC-dev-environment rule.
  Digests (`docker buildx imagetools inspect ghcr.io/<id>:<tag>`, 2026-12-09): common-utils:2 `08e5a6ad…674b`,
  uv:1 `542a0bc2…91f7`, just:1 `5c90013b…11af`, github-cli:1 `bd7ab48a…43f2`. `<id>:<tag>@sha256:` is rejected
  by the devcontainer CLI; `<id>@sha256:` builds (`devcontainer up --remove-existing-container` → success).
- AC-6: `release.yml` `release` job: `id-token: write`, `attestations: write`,
  `actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8 # v4.2.2` (tag ref resolved via
  `gh api repos/actions/attest-build-provenance/git/ref/tags/v4.2.2` → commit object, = latest release).
  `publish-pypi.yml`: `environment: pypi`, `attestations: read`, `gh attestation verify` (repo + signer workflow
  `release.yml`) for sdist and wheel before the PyPI step. `tests/test_workflows.py`: id-token only in publish +
  release jobs, `attestations: write` only in release, attest/verify/environment present and ordered. ADR
  release-telemetry amendment, CC-ci rules, `docs/release.md` (trusted publisher environment `pypi`).
- AC-7: `pyproject.toml` 0.7.0, `uv lock` (project version only), CHANGELOG `[0.7.0] - 2026-12-09`, README
  v0.6.0 → v0.7.0 (status, install commands, "no effect in", troubleshooting).
- AC-8: this folder + `docs/work/README.md` row.

AGENTS.md (owner to add; agent cannot write it): none required — no module/ADR/CC added. Optional under
"Hard rules" 5: "Devcontainer features are pinned by digest (`<id>@sha256:…`), like the base image."

Verify (devcontainer): `uv sync --locked -q && just verify` → 1965 passed, build OK; `just security` → no vulns,
ruff S clean, gitleaks no leaks, zizmor no findings.
