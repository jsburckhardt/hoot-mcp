Status: done

# #58 Opt-in move_messages (v0.6.0) — Plan

Owner decisions (binding, recorded in ADR-20261107-mail-move): capability `mail.move`, `HOOT_ALLOW_MAIL_MOVE`,
`Mail.ReadWrite`, no Google scopes; allowlist `HOOT_MAIL_MOVE_FOLDERS` (strict names, ≤10, case-insensitive
distinct); tool `move_messages(ids, folder)`; folder resolved by display name at call time (top-level only, never
created); dedicated `GraphClient.move_message` + guard for exactly that POST; no retry on ambiguous failures;
per-id results with validated `new_id`; counts-only logging.

Agent decisions (recorded here): top-level folders only (no recursive walk); `enabled_capabilities` includes
`mail.move` only with flag + Microsoft + non-empty allowlist (a useless flag does not widen login scopes); 429 with
`Retry-After` is retried (rejected-before-processing), 503 is not; invalid new id from Graph → `error/graph_error`
(the move may have happened); configured names listed in the tool description (owner config, not message data);
guard rejects duplicate JSON keys for both writes; `mail_mark._check_ids` made public as `check_write_ids`.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | Gating: absent without flag / without scope (1 WARNING) / with empty allowlist (1 WARNING) / over-scoped / on Google; present with all; mark+move together | tests/tools/test_mail_move.py (`test_absent_*`, `test_present_*`, `test_mark_and_move_together_share_the_scope`), tests/tools/test_registry.py, tests/test_config.py (`test_mail_move_*`), tests/auth/test_mail_mark_scopes.py (move tests), tests/google/gauth/test_refresh.py |
| AC-2 | Non-allowlisted folder (Inbox, DeletedItems, ids, trailing space) rejected before any request; invalid/duplicate ids too; 50 cap | `test_non_allowlisted_folder_rejected_before_any_request`, `test_invalid_id_rejected_before_any_request`, `test_cap_is_50` |
| AC-3 | Guard allows only the exact move POST; rejected variants (other paths, copy, extra/duplicate keys, query, fragment, PATCH to move, POST to mark URL, bad destination ids, raw http client) | tests/graph/test_client.py (`test_guard_rejects_move_variants`, `test_guard_blocks_before_sending_even_via_raw_http_client`, `test_move_message_*`), `test_only_non_get_requests_are_mark_patch_and_move_post`, AST `test_ast_http_client_calls_only_get_patch_and_one_post` |
| AC-4 | ADR + index, scope-capability-model/mail-mark amendments, CCs, threat model T3b, README, CHANGELOG, overview, llms.txt, AGENTS.md, version 0.6.0 | files; tests/test_llms_txt.py, tests/test_version.py |
| AC-5 | `just verify` green | devcontainer run (implementation.md) |

Single wave, one agent (all shared files: config, registry, client, auth, docs indexes). ADR first, then code +
tests, then docs.
