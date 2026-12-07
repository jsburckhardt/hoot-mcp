# Core components

| Component | Purpose | Owned paths |
|---|---|---|
| [CC-dev-environment](CC-dev-environment.md) | Development environment | `.devcontainer/**`, `justfile`, `.python-version` |
| [CC-dependencies](CC-dependencies.md) | Dependency management | `pyproject.toml`, `uv.lock`, `.github/dependabot.yml` |
| [CC-ci](CC-ci.md) | Continuous integration and repo governance | `.github/**`, `scripts/install.sh` |
| [CC-config](CC-config.md) | Configuration | `src/hoot/config.py`, `tests/test_config.py` |
| [CC-auth](CC-auth.md) | Authentication and token storage | `src/hoot/auth/**`, `tests/auth/**` |
| [CC-graph-client](CC-graph-client.md) | Microsoft Graph client | `src/hoot/graph/**`, `tests/graph/**` |
| [CC-tool-registry](CC-tool-registry.md) | MCP server and tool registry | `src/hoot/server.py`, `src/hoot/tools/**` (incl. `gmail.py`, `gmail_mark.py`, `gmail_move.py`, `gcal.py`), `tests/tools/**`, `tests/test_google_e2e.py` |
| [CC-sanitiser](CC-sanitiser.md) | Untrusted content sanitiser | `src/hoot/content/**`, `tests/content/**` |
| [CC-cli](CC-cli.md) | Command-line interface | `src/hoot/cli.py`, `tests/test_cli.py` |
| [CC-logging](CC-logging.md) | Logging and redaction | `src/hoot/logging.py`, `tests/test_logging.py` |
| [CC-fixtures](CC-fixtures.md) | Test fixture policy and recorder | `tests/fixtures/**`, `scripts/record_fixture.py`, `tests/test_record_fixture.py` |
| [CC-google-auth](CC-google-auth.md) | Google OAuth (loopback + PKCE) and token refresh | `src/hoot/google/oauth.py`, `src/hoot/google/loopback.py`, `tests/google/gauth/**` |
| [CC-google-client](CC-google-client.md) | Gmail + Google Calendar HTTP client | `src/hoot/google/**` (except `oauth.py`, `loopback.py`), `tests/google/client/**` |
