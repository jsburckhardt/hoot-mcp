Status: done

# Implementation — #8

- `src/hoot/tools/mail.py`: 4 read tools, `mail_tools(deps)` factory (no tools without `ToolDeps`).
- `src/hoot/tools/deps.py`: `ToolDeps`, `make_deps(config)`.
- `src/hoot/tools/registry.py`: `mail.read` factories; `src/hoot/cli.py`: `_cmd_serve` passes `make_deps(config)`.
- `src/hoot/graph/query.py`: `received_before` (rendered first in `$filter`, UTC `Z`); `search` + filter/orderby → `invalid_input`.
- Tests: `tests/tools/test_mail.py`, `tests/fixtures/graph/mail/*.json` (fictional, example.com), query tests,
  CLI/registry test updates.

## Deviations
- Paging uses an opaque `next_cursor` (review round 1); see CC-tool-registry.
- Attachments: `has_attachments` only.

## Verify live (assumptions)
- `receivedDateTime le … and isRead eq false` + `$orderby=receivedDateTime desc` accepted.
- `receivedDateTime lt … and isRead eq false` + `$orderby=receivedDateTime desc` accepted (no InefficientFilter).
- `receivedDateTime` stays UTC `Z` regardless of `Prefer: outlook.timezone`.
- Well-known folder `archive` exists for consumer Outlook.com accounts.

## Verification
`just format-check lint type-check test build`, `uv lock --check` in devcontainer: 448 passed. `git diff --check` clean.
