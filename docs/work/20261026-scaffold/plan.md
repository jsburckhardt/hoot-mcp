# Plan — #1 Scaffold repo

| AC | Task | Evidence |
|---|---|---|
| AC-1 | `.devcontainer/` from soft-factory (trimmed: no copilot/azure/tmux/glow; adds uv) | `devcontainer up` succeeds |
| AC-2 | `justfile` with setup, run, test, lint, format, format-check, type-check, build, verify-focused, verify | `just --list` |
| AC-3 | uv project, src layout, ruff, mypy --strict, pytest, `uv.lock` | `just verify` green |
| AC-4 | Index READMEs for ADRs, core-components, work | files exist |
| AC-5 | CI runs `just verify` in devcontainer; actions pinned by SHA, `contents: read` | workflow run green |
| AC-6 | LICENSE (MIT), .gitignore, SECURITY.md | files exist |

| AC-7 | ADRs + core-components for every decision this scaffold makes | indexes list them |

Waves: single sequential wave (small, interdependent files) — no subagents needed.

## Follow-ups (tracked elsewhere)
- Test asserting no OpenTelemetry SDK/exporter is installed → #7 (server), ADR-6.
- Build backend (hatchling) is outside uv.lock hash checking → record in ADR-6.
