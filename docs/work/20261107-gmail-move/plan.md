Status: done

# #60 Gmail move_messages to configured labels — Plan

Research folded in (small extension of #58 on the same ADR). Owner decisions (issue #60, binding): same
capability/flag/allowlist; scope `gmail.modify`; move = add configured user label + remove `INBOX` in one
`modify` POST; resolve names at call time (user labels only, exact name ignoring case, zero/multiple → error,
never create, system labels never targets); guard allows that body only for label ids the client resolved from the
configured names in this process; same tool name/models; counts-only logging.

Agent decisions: names validated with the existing `MAIL_FOLDER_NAME_RE` (so nested `a/b` labels cannot be
configured); the configured names are passed to `GoogleClient(move_label_names=...)` and `resolve_move_label`
refuses others without a request; the resolved-id set lives in the client and is shared by reference with the
guard (snapshotted per request); the guard also rejects system ids even if present in the set; a label-lookup
`not_found` (zero/multiple matches) → fixed ToolError; Google `hoot status` replaces the "no effect" warning.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | Gating on Google: flag + gmail.modify + non-empty allowlist; scope math move/mark/both; login/status warnings | tests/tools/test_gmail_move.py (`test_registered_*`, `test_not_registered`, `test_mark_and_move_together`), tests/test_config.py (`test_mail_move_folders_on_google`, `test_mail_move_capability_and_scopes`), tests/google/gauth/test_refresh.py (`test_status_mail_move_on_google`), tests/tools/test_registry.py |
| AC-2 | Non-allowlisted / system names rejected before any request; ids validated first | `test_unconfigured_or_system_folder_rejected_before_any_request`, `test_invalid_or_duplicate_ids_rejected_before_any_request`, tests/google/client/test_move.py (`test_resolve_rejects`) |
| AC-3 | Guard: only exact move body with a resolved, non-system id | tests/google/client/test_move.py (`test_guard_*`, `test_move_requires_resolved_label`) |
| AC-4 | e2e through real GoogleClient + guard | tests/test_google_e2e.py `test_google_move_messages_end_to_end` |
| AC-5 | format/lint/mypy/tests/build green | implementation.md |
