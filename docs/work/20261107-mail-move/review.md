Status: done

# #58 Review

Round 1: two parallel fresh-context reviewers, sliced — **security-core** (config, auth, Graph client + guard,
registry) and **tool/docs** (`tools/mail_move.py`, tests, README, threat model, ADR/CCs). All findings minor; no
blockers or majors. All fixed in `fix(mail): address review findings for move_messages`.

| ID | Sev | Finding | Resolution |
|---|---|---|---|
| A1 | minor | `config.py` `parse_move_folders`: only the whole value was stripped, so first/last entries tolerated surrounding spaces while middle entries were rejected | Each entry is now stripped (`" a , b "` → `("a","b")`); docstring, ADR (Decision 4 + Amendments), CC-config, README updated; tests in `tests/test_config.py` (every-entry strip, blank middle entry rejected) |
| A2 | minor | `graph/client.py`: guard body-id length `{1,512}` hard-coded | `_WRITE_ID_BODY_RE` built from `MAX_ID_LENGTH`; `test_guard_move_body_id_length_follows_max_id_length` |
| A3 | minor | `registry.py`: empty-allowlist warning not explicitly Microsoft-only; possible overlap with `hoot status` | Condition now also checks `provider == PROVIDER_MICROSOFT`; comment explains Google is already skipped and that `hoot status` reports on its own output (different command, not a duplicate log line) |
| A4 | minor | Confirm a timeout after the POST is reported as `error` (outcome unknown) at the tool layer | Confirmed (`GraphError("timeout")` → `error/timeout`, not retried); `test_timeout_after_post_is_error_outcome_unknown` |
| A5 | minor | `auth/core.py` `_silent_config` relied on the default provider | Passes `provider=PROVIDER_MICROSOFT` explicitly, with a comment |
| B1 | minor | Allowed folders not discoverable from the input schema | Per-config input model publishes `folder` `enum` (owner order); validation stays `str` + casefold; schema contract test asserts the enum for one and two folders |
| B2 | minor | No test for folder lookup failing with 500/429/timeout | `test_folder_lookup_failure_is_fixed_error_without_post` (parametrised): fixed message, no POST, Graph text absent |
| B3 | minor | No test for 3 ids with a middle 500 | `test_three_ids_middle_500_is_ok_error_ok`: ok, error/graph_error, ok; 3 POSTs |
| B4 | minor | Docs did not say the 60 s budget covers only the moves | README and threat model T3b: lookup bounded separately by the client deadline; ADR Amendments (e) |
| B5 | minor | `mail_move.py`: lookup `GraphError` passed `exc.message` through | Fixed local text `folder lookup failed (<error_code>); no message was moved` (closed `ErrorCode` only); covered by B2 test |
| B6 | nit | `isinstance(folder, str)` guard redundant | Simplified to `folder.casefold()` |
| B7 | nit | Status description did not name leftover error codes | Description now says leftovers carry `error_code` `timeout` or `auth_required` |
| B8 | nit | Threat model T3b silent on folder-name visibility | T3b residual risk notes configured names are visible to the agent (description + enum) |

Round 2: not run in this pass (orchestrator decision).
