Status: done

# #40 Opt-in mark_read (v0.3.0)
Research folded in (research.md skipped: spec fully given in issue #40; Graph has no scope narrower than
`Mail.ReadWrite` for `isRead`; gating pattern already designed in ADR-20261026-scope-capability-model).

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | `HOOT_ALLOW_MAIL_MARK` strict flag; flag → `Mail.ReadWrite` instead of `Mail.Read`; read-only scopes unchanged | tests/test_config.py (`test_mail_mark_*`), tests/auth/test_mail_mark_scopes.py (`test_read_only_login_scopes_unchanged`, `test_mark_flag_login_requests_readwrite_instead_of_read`) |
| AC-2 | Silent refresh never asks for an ungranted scope; status warns flag-without-scope; status shows granted scopes | tests/auth/test_mail_mark_scopes.py |
| AC-3 | `mark_read` absent without flag; absent with flag but no scope (+1 WARNING naming `hoot login --account NAME`); present with both; absent when over-scoped; reads register with Mail.Read or Mail.ReadWrite | tests/tools/test_mail_mark.py, tests/tools/test_registry.py |
| AC-4 | Typed `GraphClient.set_message_read`: exact PATCH method/path/body/headers; no generic write; PATCH retry only with Retry-After | tests/graph/test_client.py (`test_set_message_read_*`, `test_client_exposes_no_generic_write_method`) |
| AC-5 | Only non-GET request reachable from any registered tool is that PATCH | `test_only_non_get_request_is_the_mark_patch`, `test_http_client_used_only_in_graph_client_and_no_other_verbs` |
| AC-6 | 50-id cap; invalid/duplicate ids rejected before any request; per-id not_found/error; no content; annotations | tests/tools/test_mail_mark.py, tests/tools/test_schema_contract.py |
| AC-7 | ADR-20261029-mail-mark; scope-capability-model amendment; CC-tool-registry/config/graph-client/auth; threat model T3a; overview diagrams; README; CHANGELOG 0.3.0; version 0.3.0 + uv.lock | files, tests/test_llms_txt.py, tests/test_version.py |

Single wave, one agent (shared files: config, registry, client, docs indexes). ADR/CC first, then code + tests.
