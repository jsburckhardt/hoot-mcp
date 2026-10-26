# Verify — #1
Fresh container (`devcontainer up --remove-existing-container`, postCreate `just setup` succeeded), then `just verify`:

| AC | Evidence |
|---|---|
| AC-1 | devcontainer build + postCreate: success |
| AC-2 | justfile recipes present; `just verify` runs them |
| AC-3 | ruff format/check pass; mypy strict: no issues (3 files); pytest 2 passed; `uv lock --check` ok |
| AC-4 | index READMEs present |
| AC-5 | CI workflow `ci / verify` — see PR checks |
| AC-6 | LICENSE (MIT, pending confirmation), .gitignore, SECURITY.md |
| AC-7 | 7 ADRs + 3 CCs added and indexed |

Build: hoot_mcp-0.0.0 sdist + wheel built.
