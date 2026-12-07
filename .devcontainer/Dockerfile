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

# gitleaks for `just security` (#46): release tarball pinned by version AND sha256 (from the
# release's gitleaks_<v>_checksums.txt). Bump both together.
ARG GITLEAKS_VERSION=8.30.1
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
         amd64) a=x64;   sum=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;; \
         arm64) a=arm64; sum=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080 ;; \
         *) echo "unsupported arch $arch" >&2; exit 1 ;; \
       esac \
    && f="gitleaks_${GITLEAKS_VERSION}_linux_${a}.tar.gz" \
    && curl -fsSLo "/tmp/$f" "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/$f" \
    && echo "$sum  /tmp/$f" | sha256sum -c --strict - \
    && tar -xzf "/tmp/$f" -C /usr/local/bin gitleaks \
    && rm "/tmp/$f" \
    && gitleaks version

# Pre-create the keyring mount point owned by vscode so the named volume (and ~/.local/share
# for uv) is not root-owned.
RUN mkdir -p /home/vscode/.local/share/keyrings \
    && chown -R vscode:vscode /home/vscode/.local \
    && chmod 700 /home/vscode/.local/share/keyrings
