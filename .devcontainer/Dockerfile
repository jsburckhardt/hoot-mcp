FROM mcr.microsoft.com/devcontainers/base:ubuntu@sha256:b1e3b08610ae0b2599f57c3a492eebc93d1d26dbaefb4a0bad0caa7149e4ec95

# Opt-in dev keyring (ADR devcontainer-only-execution, amendment #29): installed but never started
# unless `just dev-keyring` / `just live` is run. Isolated from the host keyring.
# shellcheck lints the repo's shell scripts (`just shellcheck`, part of `just verify`; #44).
# apt versions are not pinned (accepted gap, ADR devcontainer-only-execution amendment #29);
# the base image is digest-pinned and Dependabot bumps it.
RUN export DEBIAN_FRONTEND=noninteractive \
    && apt-get update \
    && apt-get install -y --no-install-recommends dbus gnome-keyring libsecret-tools shellcheck \
    && rm -rf /var/lib/apt/lists/*

# Pre-create the keyring mount point owned by vscode so the named volume (and ~/.local/share
# for uv) is not root-owned.
RUN mkdir -p /home/vscode/.local/share/keyrings \
    && chown -R vscode:vscode /home/vscode/.local \
    && chmod 700 /home/vscode/.local/share/keyrings
