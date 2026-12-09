Status: done

# #45 Verify

Fresh devcontainer (`devcontainer up --workspace-folder . --remove-existing-container`, built with the committed
`devcontainer-lock.json`), then `uv sync --locked -q && just verify` and `just security`: green.

| AC | Evidence |
|---|---|
| AC-1 | `tests/google/gauth/test_refresh.py::test_status_over_scope_warns`, `tests/auth/test_auth.py::test_status_warns_excess_scopes` (hint is its own sentence) |
| AC-2 | `tests/auth/test_accounts.py` logout assertions |
| AC-3 | README "Marking mail as read" note (diff) |
| AC-4 | `PRIVACY.md` (Limited Use wording fixed in review round 1); `tests/test_llms_txt.py` links resolve |
| AC-5 | Amended in review round 1: features on major tags + `.devcontainer/devcontainer-lock.json` (version + `sha256` integrity) instead of digest refs; container rebuilt from scratch with it; ADR/CC amended |
| AC-6 | `tests/test_workflows.py` (environment, attest, verify with `--signer-workflow`, `--source-ref`, `--deny-self-hosted-runners`); `just security` (zizmor) |
| AC-7 | `uv lock --check` in `just verify`; CHANGELOG/README diff |
| AC-8 | work-index guard test |

Verified only after going public (owner): artifact attestations on the `v0.7.0` release, the `pypi` environment
reviewer gate and `gh attestation verify` in `publish-pypi`. Dependabot `devcontainers` behaviour (tag + lock-file
bumps) is confirmed at its first run.
