# CC-dev-environment: Development environment

- **Status:** Adopted
- **Type:** cross-cutting concern
- **Owns paths:** `.devcontainer/**`, `justfile`, `.python-version`
- **Related ADRs:** ADR-20261026-devcontainer-only-execution, ADR-20261026-justfile-command-surface, ADR-20261026-python-uv-toolchain

## Purpose
Defines where and how all project commands run, so humans, agents and CI share one reproducible environment.

## Touch triggers
New work touches this component if it:
- adds or changes a devcontainer feature, base image or container env
- adds/renames a justfile recipe
- changes the Python version

## Rules
- MUST run project code only inside the devcontainer
- MUST expose every command as a justfile recipe; docs reference recipes
- MUST NOT mount the host Docker socket or host secrets without an ADR
- MUST pin the base image by digest
- SHOULD keep features minimal

## Interfaces
Recipes: `setup, run, test, lint, format, format-check, type-check, build, verify-focused, verify`. Env: `UV_PROJECT_ENVIRONMENT=/home/vscode/.venv`, `UV_LINK_MODE=copy`.

## Expectations & invariants
- `devcontainer up` + `just setup` succeeds from a clean clone
- `just verify` is the single quality gate

## Testing
Recipe: `just verify` (exercised by CI).

## Exceptions
- Changes require an ADR update approved by the owner.
