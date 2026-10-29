# Changelog

All notable changes to this project are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-10-28

### Added
- Named accounts: `hoot login|status|logout --account NAME`; one keyring entry per account
  (`«client_id»:«account»`) plus a non-secret account index (`«client_id»/index`).
- `HOOT_ACCOUNT` binds `hoot serve` to exactly one account (no fallback; `auth_required` names the account).
- `hoot login --expect ADDRESS` refuses, storing nothing, if a different account signs in.
- `hoot status` without `--account` lists every known account and its signed-in address.

### Changed
- `auth_required` tool errors of a bound server name the account (`hoot login --account NAME`).

### Migration
- No action needed: without `--account`/`HOOT_ACCOUNT` the v0.1 keyring entry is used as before.
  To name it: `hoot login --account NAME`, then `hoot logout` (removes the unnamed entry), then set `HOOT_ACCOUNT`.

## [0.1.0] - 2026-10-27

### Added
- stdio MCP server (`hoot serve`) for a personal Microsoft account via Microsoft Graph.
- Device-code login (`hoot login`, `hoot status`, `hoot logout`) with MSAL; tokens stored only in the OS keyring.
- Read-only mail and calendar tools with typed pydantic inputs/outputs and typed OData queries (no raw passthrough).
- Opt-in write capabilities: registered only when `HOOT_ALLOW_<CAP>=true` **and** the scope is consented.
- Sanitiser: mail/calendar content returned inside an untrusted-content envelope.
- Release pipeline: tagged builds attach sdist, wheel, hash-pinned `requirements.lock` and `SHA256SUMS`
  to a GitHub Release; PyPI publishing via trusted publishing (OIDC), triggered manually by the owner.

### Security
- Least-privilege Graph scopes; read-only by default.
- No secrets, tokens or mail content in logs or errors (redaction filter, quiet HTTP loggers).
- No telemetry: no OpenTelemetry SDK or exporter is installed (guarded by a test).
- Python dependencies pinned in `uv.lock` (hash-pinned `requirements.lock` for releases) and CI actions pinned by
  full commit SHA. Not fully pinned yet: devcontainer features use major-version tags (e.g. `:1`, `:2`) and the
  base image is not digest-pinned; follow-up to pin them by digest.

[Unreleased]: https://github.com/jsburckhardt/hoot-mcp/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/jsburckhardt/hoot-mcp/releases/tag/v0.1.0
