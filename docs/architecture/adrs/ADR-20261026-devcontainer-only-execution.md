# ADR-20261026-devcontainer-only-execution: All project code runs inside the devcontainer

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-scaffold (issue #1)
- **Supersedes:** —

## Context
hoot-mcp is developed on a shared host (also running Hermes) by a human and an AI agent. Installing toolchains or running untrusted dependency code on the host risks contaminating it and makes results irreproducible.

## Decision
We will run every install, build, lint, type-check, test and run command inside the repository devcontainer (`.devcontainer/`), derived from the owner's soft-factory devcontainer. The host may only run git, gh, docker and the devcontainer CLI. The devcontainer does **not** get the host Docker socket (no docker-outside-of-docker) unless a future ADR justifies it.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Host venv (uv on host) | Fast, simple | Pollutes host; drift between machines | Violates host hygiene |
| soft-factory devcontainer unchanged | Zero effort | Ships copilot/azure/tmux/glow/DooD/oh-my-zsh: large attack surface | Not needed for this project |
| Nix/Docker compose | Reproducible | Extra tooling to learn/audit | Devcontainer is owner's standard |

## Consequences
- Positive: Reproducible env identical locally and in CI; host stays clean.
- Negative / trade-offs: Container build adds startup time; editors must attach to the container.
- Follow-ups: Add features only via ADR update.

## Related
- Core-components: CC-dev-environment
- ADRs: ADR-20261026-ci-in-devcontainer

## Amendments
- 2026-10-27 (#29): the image includes `dbus`, `gnome-keyring` and `libsecret-tools` for an **opt-in, isolated dev
  keyring** used only for live testing (`just dev-keyring`, `just live <args>`). It runs a private session bus inside
  the container and unlocks a dev-only keyring whose random password lives (0600) on the per-container named
  volume `hoot-dev-keyring-<devcontainerId>` together with the keyring files, so tokens survive rebuilds. The host D-Bus session and host
  keyring are **never** mounted or shared. Nothing starts unless the recipe is run; CI never runs it. The dev keyring is
  weaker than a real login keyring (password on the same volume) and is for development only; production uses the
  host OS keyring (ADR auth-token-storage). It is **not a security boundary**; never store production credentials in it. apt package versions for these
  tools are not pinned (accepted gap: digest-pinned base image, Dependabot updates). Reset by removing the volume
  (`docker volume ls | grep hoot-dev-keyring`, then `docker volume rm <name>`).
