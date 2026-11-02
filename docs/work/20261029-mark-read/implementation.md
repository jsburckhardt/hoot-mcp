Status: done

# #40 Implementation
- `src/hoot/config.py`: `HOOT_ALLOW_MAIL_MARK` → `Config.allow_mail_mark`; `CAP_MAIL_MARK` → `Mail.ReadWrite`;
  `enabled_capabilities` adds `mail.mark` iff the flag; `capability_scopes` (over-scope allowance) vs
  `required_scopes` (minus implied: `SCOPE_IMPLIES` `Mail.ReadWrite` ⊃ `Mail.Read`).
- `src/hoot/auth/core.py`: silent acquisition uses read-only scopes when the flag is set but the cache lacks
  `Mail.ReadWrite` (reads keep working); `status` warns flag-without-scope and uses `capability_scopes` for excess.
- `src/hoot/graph/client.py`: `set_message_read(id, bool)` — the only non-GET; shared `_request` with
  `is_read`; PATCH retried on 429/503 only with `Retry-After`; response body discarded.
- `src/hoot/tools/mail_mark.py` (new): `mark_read` tool + `mail_mark_tools` factory.
- `src/hoot/tools/registry.py`: `mail.mark` capability; WARNING when flagged but scope missing.
- `src/hoot/tools/base.py`, `src/hoot/server.py`: `ToolSpec.annotations` passed to `add_tool`; write specs must set
  `read_only_hint=False`.
- Tests: tests/tools/test_mail_mark.py, tests/auth/test_mail_mark_scopes.py (new); additions in
  tests/graph/test_client.py, tests/test_config.py, tests/tools/{test_registry,test_schema_contract,fakes}.py,
  tests/auth/fakes.py (records silent scopes).
- Docs: ADR-20261029-mail-mark (+ index, llms.txt, scope-capability-model amendment), CC-tool-registry/config/
  graph-client/auth, threat model T3a, overview diagrams, README "Marking mail as read", CHANGELOG 0.3.0, 0.3.0.

## Design choices
- `Mail.ReadWrite` replaces `Mail.Read` in the login request (implied); the over-scope check still allows both.
- Tool in its own module for auditability; the client method builds the body from a bool only.
- Sequential PATCHes (no `$batch`: a POST carrying arbitrary sub-requests is a wider surface).
- `auth_required` on the first id → normal sign-in error; mid-run → remaining ids `error/auth_required`, no
  further requests.
- Published input schema has no 1..50/unique constraints (mcp derives it from the bare annotation, as for
  existing tools); enforced by the handler model and `_check_ids` (tests).
