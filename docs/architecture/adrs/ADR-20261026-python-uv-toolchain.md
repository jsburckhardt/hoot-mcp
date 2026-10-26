# ADR-20261026-python-uv-toolchain: Python 3.12 with uv, hatchling, ruff, mypy strict and pytest

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-scaffold (issue #1)
- **Supersedes:** —

## Context
Need a small, typed, auditable Python toolchain. uv defaulted to Python 3.15 when unpinned.

## Decision
We will target Python >=3.12, pinned to 3.12 via `.python-version`; manage the project with uv (src layout, `uv.lock`); build with hatchling; lint/format with ruff (rules E,F,W,I,B,UP,S,SIM,RUF); type-check with mypy `--strict` over `src` and `tests`; test with pytest. Runtime library choices are decided in ADR-20261026-runtime-stack (mcp, msal, httpx2, keyring).

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Poetry / pip-tools | Mature | Slower; more moving parts | uv is owner standard |
| setuptools | Default | More config | hatchling is minimal |
| black+flake8+isort | Familiar | Three tools | ruff replaces all |
| Python 3.13+ only | Newer | Narrower compatibility | 3.12 is widely available |

## Consequences
- Positive: Fast, single-lock workflow; strict typing from day one.
- Negative / trade-offs: mypy strict raises the bar for contributions.
- Follow-ups: Stack/runtime ADR in #2.

## Related
- Core-components: CC-dependencies, CC-dev-environment
- ADRs: ADR-20261026-supply-chain-pinning
