# CC-dependencies: Dependency management

- **Status:** Adopted
- **Type:** cross-cutting concern
- **Owns paths:** `pyproject.toml`, `uv.lock`, `.github/dependabot.yml`
- **Related ADRs:** ADR-20261026-supply-chain-pinning, ADR-20261026-python-uv-toolchain

## Purpose
Keeps the dependency set small, pinned and reviewable — the main supply-chain control for a tool holding mail/calendar access.

## Touch triggers
New work touches this component if it:
- adds, removes or bumps any runtime, dev or build dependency
- changes build backend or tool config in pyproject

## Rules
- MUST pin direct dependencies to exact versions and commit `uv.lock`
- MUST justify every new runtime dependency (purpose, transitive count) in the PR/ADR
- MUST NOT add telemetry or analytics packages
- MUST install with `--locked`
- SHOULD prefer stdlib or official vendor SDKs

## Interfaces
`uv sync --locked`, `uv lock --check`.

## Expectations & invariants
- `uv lock --check` passes in verify
- No OpenTelemetry SDK/exporter installed (test added in #7)

## Testing
Recipe: `just verify` (`uv lock --check`); weekly `just security` audits the lock (pip-audit).

## Exceptions
- Changes require an ADR update approved by the owner.
