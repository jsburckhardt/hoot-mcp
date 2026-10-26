Status: done

# Review — #9

## Round 1
Findings applied (commit `fix(calendar): address review round 1`; branch rebased onto `feat/8-mail`):

| # | Sev | Finding | Resolution |
|---|-----|---------|------------|
| B1 | High | Branch not stacked on #8; mail test asserted the exact tool set | Rebased onto `feat/8-mail` (no conflicts). Mail test asserts mail tools ⊆ registered; new tests: production `make_deps` path and real `hoot serve` (signed out) list exactly the 7 read tools. |
| B2/B3 | High | Truncation guessed from counts; `scan_capped` wrong for exactly 100 | `GraphClient.paginate_page` flag: `EventsOut.truncated`; `scan_capped` from real truncation; `scanned_until` added. Cap tests rewritten: 2×50 + nextLink → capped; exactly 100, no nextLink → not capped. |
| B4 | Med | Naive datetimes in a DST gap silently shifted | UTC round-trip check → `invalid_input`; ambiguous overlap uses `fold=0` (documented); tests for both. |
| B5 | Med | Date-only input undocumented | Accepted → local midnight in `HOOT_TIMEZONE`; all-day event with a `Z` range tested; documented. |
| B6 | Low | Relied solely on Graph ordering | Stable client-side sort by parsed start. |
| B7 | Med | Ids/series_master_id unvalidated metadata | Shared `hoot.tools._meta` (from #8): bad item ids dropped (list/search) or fixed `graph_error` (get); bad `series_master_id` → null; datetimes normalised. |
| B8 | Low | Search matching not Unicode-normalised | NFC + strip Cf + casefold on query and fields. |
| B9 | Med | Non-`GraphError` exceptions escaped with text | `_guard` maps any exception to the fixed `graph_error` message, logs type name only (mail guard done in #8 round 1). |
| B10 | Low | Searched fields/flags undocumented | Tool description + CC: subject, location, bodyPreview only; `truncated`, `scan_capped`, `scanned_until`. |
| B11 | Low | Missing tests | Injection in `get_event`/`search_events`, limit/max_pages with nextLink remaining, non-GraphError (transport and handler), body cap, malicious nextLink host not followed. |

Also: `tests/tools/fakes.install` now blanks `calendar.read` factories (previously masked by `deps=None` → `[]`).

## Round 2
No blockers/majors. Accepted minors (tracked for live testing): >100 events at scanned_until may not advance on resume; fall-back hour ordering matches Graph.
