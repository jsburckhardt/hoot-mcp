Status: done

# #43 + #44 Plan

Decisions (recorded, owner prefers decide-and-record):
- Idempotency: an existing prefix whose `hoot --version` works → "already installed", exit 0; an existing prefix
  without a working hoot → refuse and ask the user to remove it; a failed run removes the prefix it created.
  Simpler than temp-install-then-move (venvs are not relocatable).
- shellcheck from apt in the Dockerfile, matching how the dev-keyring packages are installed (accepted unpinned-apt
  gap; base image digest-pinned).
- `scripts/install.sh` owned by CC-ci (owner of `docs/release.md`, the consumer path). No `just install` recipe.
- Prefix default `~/.local/share/hoot-mcp/<tag>`; optional 2nd positional arg or `HOOT_PREFIX`; tag via 1st arg,
  `HOOT_TAG`, or latest release.

| AC | Criterion | Evidence |
|---|---|---|
| AC-1 | README `## Why` explains distrust of existing MCP servers and the name "hoot" (no duplicate section) | README diff |
| AC-2 | "One server per account" is a Why principle | README diff |
| AC-3 | Azure app section notes "unverified" consent screen is expected; check app name + permissions | README diff |
| AC-4 | `llms.txt` summary has a one-sentence why | llms.txt diff; `test_llms_txt` green |
| AC-5 | `scripts/install.sh`: `set -euo pipefail`, ≤150 lines, tag/prefix args+env, latest default | file |
| AC-6 | Rejects unsafe tags before any network/path use | `install.sh '../x'` → error, exit 1 (verify.md) |
| AC-7 | Advisory signed-tag check warns, never fails | code review |
| AC-8 | Download, `sha256sum -c --strict` (shasum on macOS), files cross-checked against SHA256SUMS | code review |
| AC-9 | `uv venv --python 3.12`, `--require-hashes` lock, wheel `--no-deps`, `hoot --version`, prints path + MCP JSON | code review |
| AC-10 | No sudo, no curl\|sh, side-by-side versions, idempotent re-run | code review |
| AC-11 | shellcheck in devcontainer; `just shellcheck` in `just verify` | `just verify` green |
| AC-12 | README `### 2. Install` documents `bash scripts/install.sh [tag]`, keeps manual steps briefly | README diff |
| AC-13 | ADR justfile-command-surface, CC-dev-environment, CC-ci amended (dated); llms.txt lists scripts; CHANGELOG | diffs |
| AC-14 | Work index row present; `just verify` green | verify output |

One implementer, one wave (docs + script are small and touch shared files).
