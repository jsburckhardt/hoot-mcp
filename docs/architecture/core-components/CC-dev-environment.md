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
- MUST lock devcontainer features: major tags in `devcontainer.json` + committed `.devcontainer/devcontainer-lock.json`
  (version + `sha256` integrity; regenerate with `devcontainer upgrade --workspace-folder .` on the host; Dependabot
  `devcontainers` proposes bumps)
- SHOULD keep features minimal

## Interfaces
Recipes: `setup, run, test, lint, shellcheck, format, format-check, type-check, build, verify-focused, verify, security`. Env: `UV_PROJECT_ENVIRONMENT=/home/vscode/.venv`, `UV_LINK_MODE=copy`.

## Dev keyring (live testing)
- `just dev-keyring` starts a private session bus + gnome-keyring (Secret Service) inside the container; idempotent.
- `just live <hoot args>` runs hoot against it, e.g. `HOOT_CLIENT_ID=<id> just live login`.
- Keyring files + dev password persist on the per-container named volume `hoot-dev-keyring-<devcontainerId>`
  (mounted at `~/.local/share/keyrings`). Dev-only, not a security boundary: never store production credentials.
- Reset (locked keyring, UID change): `docker volume ls | grep hoot-dev-keyring` → `docker volume rm <name>`, rebuild.
- `just live` fails fast if the keyring cannot be started/unlocked; concurrent runs are serialised with `flock`.
- MUST NOT mount the host D-Bus socket or host keyring into the container.

## Expectations & invariants
- `devcontainer up` + `just setup` succeeds from a clean clone
- `just verify` is the single quality gate

## Testing
Recipe: `just verify` (exercised by CI).

## Exceptions
- Changes require an ADR update approved by the owner.

## Amendments
- 2026-12-07 (#44): the image adds `shellcheck` from apt (same accepted unpinned-apt gap as the dev keyring
  packages; base image digest-pinned). New recipe `just shellcheck` lints `scripts/*.sh` and `.devcontainer/*.sh`
  and runs in `just verify`.
- 2026-12-07 (#46): the image installs `gitleaks` from its GitHub release tarball, pinned by version and
  sha256 (amd64/arm64; bump both together). New recipe `just security` (needs network, not in `verify`).
