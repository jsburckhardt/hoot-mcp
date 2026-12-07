Status: done

# #43 + #44 Implementation

## Changes
- README: `## Why` lead (distrust of existing mail MCP servers, name origin), "One server per account" bullet;
  Azure section note on the "unverified" consent screen; `### 2. Install` now leads with
  `bash scripts/install.sh [tag]` and keeps the manual steps as reference (prefix per tag, `--strict`).
- `scripts/install.sh` (116 lines): validates tag (`^v[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$`) before any use,
  advisory signed-tag check via `gh api` (warns only), `gh release download` to a temp dir,
  `sha256sum -c --strict` (or `shasum -a 256 -c --strict`), wheel + lock must be listed in SHA256SUMS,
  `uv venv --python 3.12`, `--require-hashes` lock, wheel `--no-deps`, `hoot --version`, prints path + MCP JSON.
  Idempotent: working install → "already installed", exit 0; leftover non-working prefix → refuse; failed run
  removes the prefix it created. No sudo, no curl|sh.
- `.devcontainer/Dockerfile`: `shellcheck` added to the existing apt line. `justfile`: `shellcheck` recipe
  (`scripts/*.sh .devcontainer/*.sh`), run by `verify`.
- Docs: ADR justfile-command-surface, CC-dev-environment, CC-ci amendments (2026-12-07); CC-ci owns
  `scripts/install.sh` (+ CC index); `docs/release.md` points at the script; llms.txt why sentence + lists
  `scripts/risk.py` and `scripts/install.sh`; CHANGELOG Unreleased; work index row.

## Evidence (devcontainer)
- `bash -n` OK; `just shellcheck` OK (shellcheck 0.11.0); `--help` rc 0; `../../etc` and `v1.2.3;x` rejected rc 1;
  3 args → usage rc 2.
- `uv sync --locked -q && just verify`: 1954 passed, build OK.
- Not tested: a real download/install (needs GitHub release access from the host).

## AGENTS.md edits for orchestrator
None required (no new `src/hoot` module; scripts are listed in llms.txt).
