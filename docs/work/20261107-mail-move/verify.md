Status: done

# #58 Verify

ACs from `gh issue view 58`; evidence after review round 1 fixes (see review.md).

| AC | Requirement | Evidence | Result |
|---|---|---|---|
| AC-1 | Flag + scope + allowlist gating; each missing → not registered | `tests/tools/test_mail_move.py` (`test_absent_without_flag`, `test_absent_with_flag_but_no_scope_warns_once`, `test_absent_with_empty_allowlist_warns_once`, `test_absent_when_over_scoped_warns`, `test_present_with_flag_scope_and_allowlist_and_annotations`, `test_mark_and_move_together_share_the_scope`); `tests/test_config.py` (`test_mail_move_*`, incl. Google ignored); `tests/tools/test_registry.py`; `tests/auth/test_mail_mark_scopes.py` | pass |
| AC-2 | Non-allowlisted folder rejected before any request | `test_non_allowlisted_folder_rejected_before_any_request`, `test_invalid_id_rejected_before_any_request`, `test_duplicate_ids_rejected_before_any_request`, `test_cap_is_50`; lookup failures send no POST (`test_folder_lookup_failure_is_fixed_error_without_post`, `test_folder_not_resolved_exactly_once_errors_without_moving`); allowlist published as schema `enum` (`test_move_messages_schema_contract`) | pass |
| AC-3 | Write guard allows only the move POST shape; rejected variants tested | `tests/graph/test_client.py` (`test_guard_allows_exact_move_post`, `test_guard_rejects_move_variants`, `test_guard_move_body_id_length_follows_max_id_length`, `test_guard_blocks_before_sending_even_via_raw_http_client`, `test_move_message_*`); `test_only_non_get_requests_are_mark_patch_and_move_post` | pass |
| AC-4 | ADR + CC / threat model / README / llms.txt / overview updated | ADR-20261107-mail-move (+ Amendments for review round 1), CC-config, CC-tool-registry, CC-graph-client, CC-auth, `docs/threat-model.md` T3b, README, overview, llms.txt, AGENTS.md layout; `tests/test_llms_txt.py` | pass |
| AC-5 | `just verify` green | devcontainer `just verify`, tail below | pass |

## `just verify` (devcontainer) tail

```
tests/tools/test_registry.py .................................           [ 99%]
tests/tools/test_schema_contract.py .....                                [100%]

============================ 1867 passed in 18.29s =============================
just build
rm -rf dist
uv build
Building source distribution...
Building wheel from source distribution...
Successfully built dist/hoot_mcp-0.6.0.tar.gz
Successfully built dist/hoot_mcp-0.6.0-py3-none-any.whl
```
