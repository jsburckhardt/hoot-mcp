FROM mcr.microsoft.com/devcontainers/base:ubuntu@sha256:91eff046d5c12318fc98e59258982b87ba896c467427ed8b5dab5a02107a5db7

# Opt-in dev keyring (ADR devcontainer-only-execution, amendment #29): installed but never started
# unless `just dev-keyring` / `just live` is run. Isolated from the host keyring.
# apt versions are not pinned (accepted gap, ADR devcontainer-only-execution amendment #29);
# the base image is digest-pinned and Dependabot bumps it.
RUN export DEBIAN_FRONTEND=noninteractive \
    && apt-get update \
    && apt-get install -y --no-install-recommends dbus gnome-keyring libsecret-tools \
    && rm -rf /var/lib/apt/lists/*

# Pre-create the keyring mount point owned by vscode so the named volume (and ~/.local/share
# for uv) is not root-owned.
RUN mkdir -p /home/vscode/.local/share/keyrings \
    && chown -R vscode:vscode /home/vscode/.local \
    && chmod 700 /home/vscode/.local/share/keyrings
