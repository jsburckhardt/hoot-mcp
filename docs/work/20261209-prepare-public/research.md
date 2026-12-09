Status: done

# #45 Research — prepare going public and PyPI (v0.7.0)

Issue #45 checklist; this item covers the repo-side prep PR only (owner settings — visibility, rulesets, secret
scanning, PyPI trusted publisher, Google app publishing — stay with the owner).

Findings:
- **Status scope warning:** `auth/core.py` (`status`) and `google/oauth.py` (`status`) compute "granted scopes exceed
  enabled capabilities" from `enabled_capabilities(config)`, i.e. the `HOOT_ALLOW_*` env of the shell running
  `hoot status`. Flags usually live only in the MCP client's server `env`, so the warning fires falsely.
- **Logout label:** `cli._cmd_logout` formats `(account {label})` and `_logout_label` returns `DEFAULT_LABEL`
  = `(default)` → `(account (default))`.
- **Ids with `/`:** `graph/validation.validate_id` (read) allows `/`; `validate_write_id` (`[A-Za-z0-9_\-=+]`) does
  not. `tools/mail_mark.check_write_ids` (also used by `mail_move`) rejects the whole call with `invalid_input`.
  Gmail ids are `^[0-9a-f]{8,32}$`, so Gmail is unaffected.
- **Devcontainer features** were on major tags (ADR supply-chain-pinning alternative "digest-pin features" was
  rejected earlier). The devcontainer CLI accepts `<id>@sha256:<digest>` but not `<id>:<tag>@sha256:<digest>`
  (measured: `devcontainer up` failed "Feature … could not be processed"). Dependabot supports the
  `devcontainers` ecosystem.
- **Release:** `release.yml` `release` job holds the verified artifacts and runs no repo code → right place to
  attest. `actions/attest-build-provenance` needs `id-token: write` + `attestations: write`; `gh attestation verify`
  needs read access to attestations (`attestations: read`). Attestations and environment required reviewers are
  unavailable on free private repos → active once public.
- **Version:** single source `pyproject.toml` `version` (`hoot.__version__` reads metadata); `uv.lock` records the
  project version, so `uv lock` is needed.
