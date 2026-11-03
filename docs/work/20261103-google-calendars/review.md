# Review — Google non-primary calendars (#55)

Status: done

## Round 1

| # | Finding | Resolution |
|---|---------|------------|
| 1 | `parse_calendars` accepted the alias `primary` (shadows the real primary calendar) | Alias `primary` rejected (entry position only, no echo). Alias equal to any id (its own, earlier or later entry) was already rejected by the shared name set; now covered by tests (`tests/test_config.py`) |
| 2 | `list_events_many`: a non-`GraphError` exception left sibling requests running | Tasks are cancelled and awaited, then the original exception is re-raised unwrapped; test `test_list_events_many_unexpected_error_cancels_siblings` |
| 3 | Docs implied every per-calendar failure lands in `calendar_errors` | README, CHANGELOG and the field description now say: only `not_found`/`forbidden` are reported; auth/timeout/throttle/other errors fail the call; if all calendars fail, the first error is raised |
| 4 | `scanned_until` boundary semantics unclear | Documented as inclusive (results complete up to and including it; continue with `start = scanned_until`, events at that start may repeat) in the tool description, output schema and README |
| 5 | Capped calendar whose last kept event has an unparseable start | `until` uses the last parseable kept start; if none, `scanned_until` is null while `scan_capped` is true (documented: narrow the range); two tests |
| 6 | `scanned` semantics | Documented: matches inspected, may include matches dropped by the cut-off or as duplicates |
| 7 | Same event in several configured calendars returned twice | `dedupe()` by `(iCalUID, start)` plus `id`, first configured calendar's copy/label kept; events with invalid ids never shadow; applied to list and search; test; README/CHANGELOG |
| 8 | Threat model: calendar ids (often email addresses) appear outside the envelope | T16 residual risk states ids/aliases are config metadata in descriptions/outputs/errors; recommends aliases (also README) |
| 12 | `CALENDAR_ID_RE` is unanchored | Comment: use only with `fullmatch` |

Process note: one source edit in this round was applied with a host Python helper instead of the patch tool (same resulting content; reviewed via `just verify`).

## Round 2
No blockers/majors. Accepted minors: same-iCalUID copies without a parseable start collapse into one (bad data only); dedupe by bare id assumes no cross-calendar id clash (Google ids are per-calendar; clash very unlikely).
