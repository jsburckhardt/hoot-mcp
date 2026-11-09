Status: done

# #60 Implementation
- `src/hoot/config.py`: `GOOGLE_CAPABILITY_SCOPES[mail.move] = gmail.modify`; `HOOT_MAIL_MOVE_FOLDERS` parsed for
  both providers; `enabled_capabilities` adds `mail.move` iff flag + non-empty folders (any provider).
- `src/hoot/google/client.py`: `MOVE_BODY_RE`, `SYSTEM_LABEL_IDS`, `is_system_label_id`, `move_body`;
  `check_google_request(..., move_labels=frozenset())` accepts the byte-exact move body only for a non-system id
  in `move_labels`; `_GoogleWriteGuard` reads the client-held resolved-id set (snapshot per request);
  `GoogleClient(move_label_names=...)`, `resolve_move_label(name)`, `move_message(id, label_id)`.
- `src/hoot/tools/gmail_move.py` (new): `move_messages` for Google, reusing the Microsoft models; `SEND_WARNING`.
- `src/hoot/tools/registry.py`: `mail.move` Google scopes + factory; empty-list WARNING for both providers.
- `src/hoot/tools/deps.py`: passes `config.mail_move_folders` to `GoogleClient`.
- `src/hoot/google/oauth.py`: status warns per enabled write tool without `gmail.modify` and on an empty folder
  list (replaces "no effect"); `MODIFY_WARNING` names both tools. `src/hoot/cli.py`: login warning when
  `mail.mark` or `mail.move` is enabled.
- Tests: new `tests/google/client/test_move.py`, `tests/tools/test_gmail_move.py`; e2e
  `test_google_move_messages_end_to_end`; updated config/registry/refresh/guard-AST tests; `FakeGoogleClient`
  gains `resolve_move_label`/`move_message`.
- Docs: ADR-20261107-mail-move Amendments (#60), CC-google-client, CC-tool-registry, CC-config, CC-auth,
  CC-google-auth, CC index, overview, threat model (T3b, T13), README, CHANGELOG (0.6.0), llms.txt, work index.

## Verification
See the commit's gate run (ruff format --check, ruff check, mypy, pytest, uv lock --check, uv build).

## Deviations / notes
- AGENTS.md layout line (`tools/{gmail,gmail_mark,gcal}.py`) not updated: the file is write-protected for
  subagents; orchestrator must add `gmail_move`.
- Nested Gmail labels (`a/b`) cannot be configured (existing name regex has no `/`).
