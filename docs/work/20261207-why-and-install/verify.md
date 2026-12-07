Status: done

# #43 + #44 Verify

`uv sync --locked -q && just verify` in the devcontainer: green (1954 passed; build OK).

| AC | Evidence |
|----|----------|
| AC-1 | README `## Why` (distrust of existing mail MCP servers, name origin), single section |
| AC-2 | README Why: "One server per account" bullet |
| AC-3 | README Azure section: unverified consent screen note (plus Google equivalent, review #8) |
| AC-4 | `llms.txt` summary sentence; `test_llms_txt` green |
| AC-5 | `scripts/install.sh`: `set -euo pipefail`, 116 lines, TAG/PREFIX args + `HOOT_TAG`/`HOOT_PREFIX`, latest by default |
| AC-6 | `install.sh v1.0.0abc`, `../x`, `v1.0.0rc1/..` → "refusing unsafe or invalid tag", exit 1, before any network/path use |
| AC-7 | Signed-tag check only calls `warn` (code review) |
| AC-8 | Downloads only wheel/lock/SHA256SUMS; exact-name filtered sums, `-c --strict` (shasum on macOS); awk filter checked against a synthetic sums file |
| AC-9 | `uv venv --python 3.12`, `--require-hashes`, `--no-deps`, `hoot --version`, prints path + MCP JSON (code review) |
| AC-10 | No sudo/curl\|sh; per-tag prefix; re-run no-op, different version errors (code review) |
| AC-11 | `shellcheck scripts/install.sh` clean; `just shellcheck` part of `just verify` |
| AC-12 | README `### 2. Install` documents `bash scripts/install.sh [tag]` + manual steps |
| AC-13 | ADR/CC amendments, llms.txt, CHANGELOG in commit 3f772c1 |
| AC-14 | Work index row present; `just verify` green |

`bash scripts/install.sh --help` prints usage. **Untested:** a real end-to-end install from a GitHub
release (needs `gh` auth and network) — pending an owner run.
