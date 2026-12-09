Status: done

# #45 Plan

Owner-approved scope: step 1 of #45 (prep PR before going public; first PyPI version v0.7.0). One branch, one
implementer, sequential.

| AC | Requirement | Task | Evidence |
|---|---|---|---|
| AC-1 | `hoot status` over-scope warning tells the user to set `HOOT_ALLOW_*` flags in the shell too (Microsoft + Google) | `config.FLAGS_HINT` used by both `status` warnings; README note | `tests/google/gauth/test_refresh.py::test_status_over_scope_warns`, MS tests in `tests/tools/test_mail_{mark,move}.py` still green |
| AC-2 | Logout label for the unnamed account has no double brackets | `cli._cmd_logout` prints `(default account)` | `tests/auth/test_accounts.py` logout assertions |
| AC-3 | README states that Microsoft ids containing `/` cannot be marked/moved | README "Marking mail as read" note | diff |
| AC-4 | `PRIVACY.md` (self-hosted, no author data, keyring, data flows, no telemetry, Google Limited Use, revoke, contact) linked from README + llms.txt; owned by a CC | PRIVACY.md, README, llms.txt, CC-ci owns path | `tests/test_llms_txt.py` (links resolve) |
| AC-5 | Devcontainer features pinned by digest; container builds; Dependabot `devcontainers` ecosystem; ADR/CC amended | devcontainer.json, dependabot.yml, ADR supply-chain-pinning, CC-dev-environment | `devcontainer up --remove-existing-container` + `just verify` |
| AC-6 | `publish-pypi` uses `environment: pypi` and verifies attestations before upload; `release` job attests sdist+wheel with SHA-pinned action and only `id-token`/`attestations: write` added; tests enforce it; ADR/CC/docs updated | workflows, `tests/test_workflows.py`, ADR release-telemetry, CC-ci, docs/release.md | `tests/test_workflows.py`, `just security` (zizmor) |
| AC-7 | Version 0.7.0, CHANGELOG `[0.7.0] - 2026-12-09`, README install commands v0.7.0 | pyproject, uv.lock, CHANGELOG, README | `uv lock --check` in `just verify` |
| AC-8 | Work docs + index row | this folder, docs/work/README.md | `tests` work-index guard |

Decisions: attest in the `release` job (no repo code, already has the checksum-verified files) rather than `build`
(runs repo code in the devcontainer). Verify with `--signer-workflow …/release.yml` so only attestations from our
release workflow count. Feature pin form `<id>@sha256:` (tag form rejected by the CLI); tags recorded in the ADR.
