Status: done

# Review — opt-in mark_read (#40)

Round 1 (fresh-context reviewer on the v0.3 diff). All findings resolved in
`fix(mail): harden mark_read per review round 1`.

| # | Finding | Resolution | Evidence |
|---|---|---|---|
| 1 | Write path accepted `/` (encoded `%2F`) in ids | `validate_write_id`: `[A-Za-z0-9_\-=+]{1,512}`, returned segment asserted `%`-free; used by `set_message_read` and `mark_read` pre-check | `tests/graph/test_client.py::test_set_message_read_invalid_id_sends_nothing`, `tests/tools/test_mail_mark.py::test_invalid_id_rejected_before_any_request` (`a/b`, `?`, `#`, `%2F`, `..`) |
| 2+3 | Only-PATCH guarantee was test-only; hidden `is_read` argument let the generic request path PATCH; regex source scan | Production `_WriteGuard` transport → `check_request`: non-GET only `PATCH` to `^https://graph\.microsoft\.com/v1\.0/me/messages/[A-Za-z0-9_\-=+]+$` with body exactly `{"isRead": bool}`, raised before sending. GET and mark now have separate send paths (`_send_get`/`_send_mark`) over a shared retry loop. Regex scan replaced by AST scan (forbidden HTTP/dynamic-import modules, no `getattr`/`setattr` on the client, `_http` only in `graph/client.py`, `_http` calls only `get`/`patch`/`aclose`) | `test_guard_rejects` (other methods, paths, query, fragment, extra/typed body fields), `test_guard_blocks_before_sending_even_via_raw_http_client`, `test_ast_*` |
| 4 | Docs overstated the runtime recording test | ADR, CC-graph-client, CC-tool-registry, threat model: recording/AST tests are smoke; the guard is the enforcement | docs diff |
| 5 | No overall bound per call | `MARK_DEADLINE_S` = 60 s per `mark_read`; leftovers `error`/`timeout`; `error` ≠ unchanged documented (tool description, output field, README, ADR) | `test_overall_deadline_marks_leftovers_timeout` |
| 6 | T3a understated mass-change risk | T3a: whole mailbox via paging, no record of previous state, recommend client approval; INFO log of changed count (no ids) | `test_logs_count_of_changed_ids_only` |
| 7 | Silent when flag + consent but over-scoped | One WARNING naming the flag and the consent-revocation URL | `test_absent_when_over_scoped_warns` |
| 8 | Docs claimed `uniqueItems`/1..50 in the schema; the published schema had only `{type: array, items: string}` | Root cause: `ToolSpec.as_function` published bare annotations. Now publishes `Annotated[type, *metadata, Field(description, json_schema_extra)]` for all tools | `tests/tools/test_schema_contract.py::test_mark_read_schema_contract` asserts `minItems`/`maxItems`/`uniqueItems` and rejects `[]`, duplicates, 51 ids |
| 9 | "v1" wording | "this version" in README bullet, CC-auth, CC-config (product-version table labels `v1`/`v2` kept: they name releases) | docs diff |
| 10 | README opening said "read-only" | "read-only by default" | README.md |

Gates (devcontainer): `uv lock --check`, `ruff format --check`, `ruff check`, `mypy`, `pytest` (1099 passed), `uv build`; `git diff --check` on host.

## Round 2
No blockers/majors. Live metadata check (owner's two accounts, 400 ids across inbox/sent/archive/deleted): all ids match the strict write charset; only `-`, `_`, `=` observed (no `/` or `+`). Backlog: README note that ids with `/` cannot be marked.
