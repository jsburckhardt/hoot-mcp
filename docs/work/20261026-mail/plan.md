Status: done

# Plan — #8

| AC | Task | Evidence |
|---|---|---|
| AC-1 list_folders/list_messages/get_message/search_messages registered (mail.read, READ, no flag) | `tools/mail.py`, registry factory | `test_registered_without_any_write_flag` |
| AC-2 user content only inside one-nonce Envelope | `envelope(...)` per response | `assert_single_nonce`, injection fixture tests |
| AC-3 correct Graph URL/$select/Prefer/paging stop | Query + paginate | `test_list_messages_follows_next_link_and_stops_at_limit`, `test_get_message_text_body…` |
| AC-4 search never combined with $filter/$orderby | `Query` guard | `test_search_messages_no_filter_or_orderby`, `test_search_cannot_combine…` |
| AC-5 errors fixed; auth_required → `Not signed in: run \`hoot login\`` | `_guard` | `test_auth_required_maps_to_fixed_message` |
| AC-6 bad ids/folders rejected before any request | `validate_id` | `test_get_message_rejects_bad_ids`, `test_list_messages_rejects_bad_input` |
| AC-7 production deps wired into `hoot serve` | `tools/deps.py`, `cli._cmd_serve` | `test_serve_runs_stdio_with_granted_scopes`, `test_make_deps_builds_graph_client` |
| AC-8 schema contract | MCP schemas | `test_mail_schemas_validate_real_outputs` |

CC change first: CC-graph-client (`Query.received_before`, search-combination guard), CC-tool-registry (tools, deps).
