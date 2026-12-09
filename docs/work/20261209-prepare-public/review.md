Status: done

# #45 Review

## Round 1 (fresh-context reviewer on `main...chore/45-prepare-public`)
| # | Severity | Finding | Resolution |
|---|---|---|---|
| 1 | major | `release.yml` attestation step fails on a free private repo | Kept fail-closed (no `if:` workaround); `docs/release.md` step 0: make the repo public and create the `pypi` environment BEFORE pushing the `v0.7.0` tag |
| 2 | major | `PRIVACY.md` Google Limited Use said "not transferred to any third party" while hoot hands data to the MCP client | Reworded: not transferred to the author; transferred only to the MCP client/AI agent you configure, at your direction; not sold, no ads; hoot does not train models; client/provider responsible for its own handling |
| 3 | minor | `PRIVACY.md` absolute "logs no content" claim | "is designed not to log message content, tokens or message ids", pointing to CC-logging and `tests/test_logging.py` |
| 4 | minor | `gh attestation verify` did not bind source ref / runner type | Added `--source-ref "refs/tags/$TAG"` (TAG from `inputs.tag` via env) and `--deny-self-hosted-runners`; `tests/test_workflows.py` asserts both |
| 5 | minor | Dependabot can't bump `<id>@sha256:` feature refs | Features back on major tags + committed `.devcontainer/devcontainer-lock.json` from `devcontainer upgrade` (version + sha256 integrity, same digests as before); ADR supply-chain-pinning amendment, CC-dev-environment rule, CHANGELOG, llms.txt updated (`.devcontainer/**` already owned by CC-dev-environment) |
| 6 | nit | `FLAGS_HINT` spliced lowercase after `;` | Own sentence starting uppercase in both status warnings; Microsoft test `test_status_warns_excess_scopes` asserts the hint |
