Status: done

# #42 Implementation

Plan: [plan.md](plan.md). One wave of three parallel agents with disjoint write scopes (frozen interfaces in the
plan), merged A → B → C into `feat/42-gmail`, then a lead integration commit.

## Agent A — config, auth dispatch, Google OAuth, CLI (`5c25fbf`)
- `src/hoot/config.py`: `HOOT_PROVIDER`, `HOOT_GOOGLE_CLIENT_ID`/`_SECRET` (strict regexes, secret `repr=False`,
  never echoed); Google scope constants; `capability_scopes` / `required_scopes(caps, provider)`
  (`gmail.modify` implies `gmail.readonly`; no `offline_access` on Google).
- `src/hoot/auth/`: provider dispatch for `get_access_token`, `granted_scopes`, `status`, `login`, `logout`;
  Google keyring entries `google:«client_id»[:«account»]`; `logout_detail`, `consent_url`; `AuthError` gains
  `provider` and a fixed `hint` (Google 7-day refresh expiry).
- `src/hoot/google/oauth.py`, `loopback.py`: PKCE S256 + state, `127.0.0.1` port-0 listener, hidden paste fallback,
  token exchange, refresh under lock with rotation, revoke, `--expect` via Gmail profile.
- `src/hoot/cli.py`: `--provider`, `--browser`; `gmail.modify` warning at login. `src/hoot/logging.py`: secret redaction.
- Tests: tests/test_config.py, tests/auth/**, tests/google/gauth/** (renamed, see lead), tests/test_cli.py,
  tests/test_logging.py.

## Agent B — Google HTTP client (`affb37e`)
- `src/hoot/google/client.py`: `GoogleClient` typed methods per CC-google-client, `_GoogleWriteGuard` →
  `check_google_request` (GET to the two prefixes; only the exact modify POST bodies), per-call deadline,
  `pageToken` validation, error mapping to fixed `GraphError` codes.
- `src/hoot/google/validation.py`: message/label/event ids, page token, `gmail_query`, `rfc3339`, `before_epoch`
  (all raise `GraphError("invalid_input")`).
- Tests: tests/google/client/** (client, guard table, validators).

## Agent C — tools, registry, fixtures (`41dd18a`)
- `src/hoot/tools/gmail.py`, `gmail_mark.py`, `gcal.py`: same tool names/output models as Microsoft, mapping per
  ADR-20261102-google-provider (labels as folders, cursor, MIME walk, Envelope-only content).
- `src/hoot/tools/registry.py`, `deps.py`, `server.py`: provider-keyed `Capability.scopes`/`factories`,
  `scope_key(scope, provider)`, `ToolDeps(graph | None, config, google | None)` with `require_graph`/`require_google`,
  `make_deps` builds one client per provider.
- tests/fixtures/google/** (scrubbed), recorder + fixture guard Google rules, tests/tools/**.

## Lead integration
- **mypy**: tests/google/auth imported a top-level `google_auth_fakes` module (no `__init__.py`, to avoid a name
  clash with `tests/auth`). Renamed to the package `tests/google/gauth/` with `fakes.py` and relative imports (mypy and pytest both pass).
  Side effect: the fixture guard scans every `tests/**/fakes.py`, so it now scans this one; its fake client id,
  secret and auth code were reshaped (FAKE prefix / short segments) to pass the id-shape rule.
- **Module map**: `src/hoot/google` owned by CC-google-client (`src/hoot/google/**`, with `oauth.py`/`loopback.py`
  carved out for CC-google-auth); Google tools listed under CC-tool-registry; llms.txt and AGENTS.md layout updated.
- **Interface check A/B ↔ C** (all matched): `capability_scopes(enabled, "google")` exact URLs, no
  `offline_access`; validators raise `GraphError("invalid_input")`; `before_epoch` used for `before:`;
  `GoogleClient(token_provider=…)` keyword. One seam fixed: `gcal` asked for `max_results=limit` with up to 5 pages,
  so the client could fetch up to 5 × `limit` events to return `limit`; now one page (`max_pages=1`), and a pending
  `nextPageToken` is the `truncated`/`scan_capped` signal (same output, ≤1 request).
- **End-to-end test** tests/test_google_e2e.py: env → `load_config` → `build_server` → MCP client → all 8 tools
  through the real `GoogleClient` and write guard on a fixture-backed `MockTransport` (exactly one non-GET, the
  modify body); guard blocks a DELETE before the transport; a Microsoft config registers the Microsoft factories
  only and reaches only `graph.microsoft.com`.
- **Docs**: ADRs/CCs Proposed → Accepted with dated Amendments (B's narrower retry rule; C's provider-keyed
  registry; A's `logout_detail`/`consent_url`/keyword-only login args/`AuthError` provider+hint); overview
  component diagram + Google login sequence + provider dispatch note (render-checked); threat model T12 no longer
  "proposed"; README Google setup, config/permissions/feature tables, security notes, troubleshooting;
  CHANGELOG 0.4.0; version 0.4.0 (`pyproject.toml`, `uv.lock`).

## Deviations from the plan
- Retries: 429/503/rate-limit 403 only with `Retry-After` (plan: 429/5xx) — no blind retries, recorded in
  ADR/CC amendments.
- Calendar paging: one page instead of 50 × ≤5 (above).
- Google auth tests live in `tests/google/gauth/` instead of `tests/google/auth/`.
- AC-12 (live test incl. the > 7-day refresh claim for unverified In-production apps) remains for the owner;
  README states the 7-day behaviour as per Google's documentation, pending live confirmation.
