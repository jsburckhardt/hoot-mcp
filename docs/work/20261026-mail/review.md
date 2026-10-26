Status: done

# Review — #8

## Round 1
Findings applied (commit `fix(mail): address review round 1`):

| # | Sev | Finding | Resolution |
|---|-----|---------|------------|
| A1/A6 | High | `next_before` paging skipped messages sharing the boundary timestamp; second-precision filter | Opaque `next_cursor` (base64url JSON: boundary receivedDateTime full precision + ids returned at it). Next page uses `receivedDateTime le X`, over-fetches by the seen ids and drops them. `Query.received_on_or_before` added; `lt`/`le` rendered at full precision (`isoformat`, `Z`). Sub-µs Graph digits rounded up. Test: two messages share a timestamp across the page boundary. |
| A2 | High | `unread_only` without `before` dropped `$orderby` (relied on default order) | Always `$orderby=receivedDateTime desc`; with `unread_only` the filter leads with `receivedDateTime le <cursor or now+1d>`. `orderby=None` branch removed. |
| A3 | Med | `deps=None` silently produced zero tools | `deps` required in `build_server`/`run_stdio`; factories call `require_deps` → `TypeError`. `python -m hoot.server` uses `make_deps`. Tests use `fake_deps()`; CLI test drives the real `hoot serve` path signed out and lists all mail tools. |
| A4 | Med | `GraphClient` never closed | `run_stdio` closes `deps` in `finally` (`ToolDeps.aclose`); tests for normal exit and error. |
| A5 | Med | Metadata outside the envelope unvalidated | `hoot.tools._meta`: ids checked with the `validate_id` charset/length (required → fixed `graph_error`, optional `parent_id` → dropped); datetimes parsed and re-emitted normalised. Reused by calendar. |
| A7 | Low | Folder names case-sensitive, list incomplete | Case-insensitive; added `outbox`, `msgfolderroot`, `scheduled` (documented Graph well-known names); list documented in CC and schema description. |
| A8 | Low | HTML body passed through if Graph ignored `Prefer` | Non-`text` bodies stripped via stdlib `html.parser`; `body_was_html` flag. |
| A9 | Low | `list_folders` hid truncation | `ListFoldersOut.truncated`. |
| A10/A11 | Low | Missing tests | Query search+filter rejection, cursor round-trip/rejection, invalid `parent_id` dropped, invalid item id → fixed error, server-level "only `content` carries user text". |
| extra | — | Calendar needs truncation info | `GraphClient.paginate_page` → `(items, truncated)`; `paginate` unchanged for callers; parametrised tests. |
| extra (B9) | — | Non-`GraphError` exceptions | Mail `_guard` maps any other exception to the fixed `graph_error` message, logs the type name only. |

## Round 2
No blockers/majors. Accepted minors (tracked for live testing): cursor not bound to folder/unread_only (only affects caller's own paging); >50 same-timestamp messages may repeat; extreme cursor dates map to graph_error not invalid_input.
