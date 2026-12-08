set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

# List recipes
default:
    @just --list

# Install pinned dependencies (from uv.lock) and Python
setup:
    uv sync --locked

# Run the MCP server over stdio
run *args:
    uv run --locked hoot {{args}}

# Run tests
test *args:
    uv run --locked pytest {{args}}

# Lint with ruff
lint:
    uv run --locked ruff check .

# Format and auto-fix
format:
    uv run --locked ruff format .
    uv run --locked ruff check --fix .

# Check formatting
format-check:
    uv run --locked ruff format --check .

# Type-check (mypy strict)
type-check:
    uv run --locked mypy

# Build sdist and wheel (verify runs `uv lock --check` first)
build:
    rm -rf dist
    uv build

# Hash-pinned runtime lock for release consumers (ADR-20261026-release-telemetry)
export-lock:
    mkdir -p dist
    uv export --locked --no-dev --no-emit-project --format requirements-txt > dist/requirements.lock

# Fast loop while building
verify-focused:
    just lint
    just type-check
    just test

# Full gate: run before review and in CI
verify:
    git diff --check
    uv lock --check
    just format-check
    just lint
    just shellcheck
    just type-check
    just test
    just build

# Security scanners (needs network; not part of verify). Runs all, writes dist/security-report.md, fails on any finding
security:
    #!/usr/bin/env bash
    set -uo pipefail
    mkdir -p dist
    report=dist/security-report.md
    req="$(mktemp)"
    trap 'rm -f "$req"' EXIT
    fail=0
    echo "# Security scan" > "$report"
    scan() {
        local name="$1"; shift
        printf '\n## %s\n\n````\n' "$name" >> "$report"
        if "$@" 2>&1 | tee -a "$report"; then res=pass; else res=FAIL; fail=1; fi
        printf '````\n\n%s: **%s**\n' "$name" "$res" >> "$report"
    }
    # pip-audit must never pass on a failed or empty export
    if uv export --locked --no-emit-project --format requirements-txt -q > "$req" && [ -s "$req" ]; then
        scan "pip-audit (uv.lock incl. dev)" uv run --locked pip-audit --strict --require-hashes --disable-pip --progress-spinner off -r "$req"
    else
        printf '\n## pip-audit (uv.lock incl. dev)\n\nuv export failed or produced no requirements: **FAIL**\n' >> "$report"
        fail=1
    fi
    scan "ruff S (bandit rules)" uv run --locked ruff check --select S src
    scan "gitleaks (git history)" gitleaks git --redact --no-banner .
    scan "zizmor (workflows)" uv run --locked zizmor --offline .github/workflows
    exit "$fail"

# Lint shell scripts (scripts/install.sh is run by end users on their host, not here)
shellcheck:
    shellcheck scripts/*.sh .devcontainer/*.sh

# Start the isolated dev keyring (Secret Service on a private bus) inside the devcontainer
dev-keyring:
    @bash .devcontainer/dev-keyring.sh

# Run hoot against the dev keyring, e.g. `just live login`, `just live status`
live *args:
    #!/usr/bin/env bash
    set -euo pipefail
    addr="$(bash .devcontainer/dev-keyring.sh)"
    DBUS_SESSION_BUS_ADDRESS="$addr" uv run --locked hoot {{args}}

# Review tier of the current branch from changed paths (REVIEW.md); default base origin/main
risk base="origin/main":
    uv run --locked python scripts/risk.py {{base}}

# Scrub one Graph JSON payload from stdin into a fixture on stdout (CC-fixtures); never writes files
record-fixture:
    @uv run --locked python scripts/record_fixture.py
