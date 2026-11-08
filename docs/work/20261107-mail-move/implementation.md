Status: done

# #58 Implementation
- `src/hoot/config.py`: `HOOT_ALLOW_MAIL_MOVE` → `allow_mail_move`; `HOOT_MAIL_MOVE_FOLDERS` → `mail_move_folders`
  (`parse_move_folders`, `MAIL_FOLDER_NAME_RE`, `MAX_MOVE_FOLDERS`; ignored + WARNING for Google);
  `CAP_MAIL_MOVE` → `Mail.ReadWrite` (Microsoft only); `MAIL_READWRITE_CAPS`; `enabled_capabilities` adds
  `mail.move` iff flag + Microsoft + folders.
- `src/hoot/auth/core.py`: `_silent_config` drops both ReadWrite flags without the grant; `status` warns per flagged
  tool and for flag-without-folders. `src/hoot/google/oauth.py`: status warns the move flag has no effect.
- `src/hoot/graph/query.py`: `Query.display_name` → `displayName eq '…'` (validated, `'` doubled, not combinable).
- `src/hoot/graph/client.py`: `MOVE_URL_RE`; `check_request` allows the move POST with `{"destinationId": id}` only
  and rejects duplicate JSON keys; `_send_move` (only `_http.post`); `move_message` returns the validated new id;
  `_with_retries(retry_statuses=)` (move: 429 only, with Retry-After).
- `src/hoot/tools/mail_move.py` (new): `move_messages` + `mail_move_tools`. `mail_mark.check_write_ids` (renamed).
- `src/hoot/tools/registry.py`: `mail.move` capability; `Capability.list_attr/list_env` + empty-list WARNING.
- Tests: tests/tools/test_mail_move.py (new); additions in tests/graph/test_client.py, tests/test_config.py,
  tests/auth/test_mail_mark_scopes.py, tests/google/gauth/test_refresh.py, tests/tools/{test_registry,
  test_schema_contract,test_mail_mark,fakes}.py.
- Docs: ADR-20261107-mail-move (+ index, llms.txt), amendments to ADR scope-capability-model and mail-mark,
  CC-tool-registry/config/graph-client/auth/google-auth, threat model T3b (+T1/T10), overview (component node,
  login/serve notes, move sequence), README (features, status, config table, capabilities, "Moving mail",
  troubleshooting), CHANGELOG 0.6.0, version 0.6.0 (pyproject, uv.lock), AGENTS.md layout.

## Design choices
- Gating order for writes: provider scopes → flag → required list (WARNING) → enabled → scope granted (WARNING) →
  not over-scoped (WARNING): exactly one WARNING per misconfiguration.
- Folder name validated twice (config parse and `Query`); the configured spelling (not the agent's) is sent.
- Folder lookup errors raise `ToolError` before any move; `auth_required` there gives the usual sign-in message.
- Published input schema: `ids` 1..50 unique, `folder` 1..64 chars; the allowlist match is enforced in the handler
  (the names are not published as an enum; they are listed in the description).
