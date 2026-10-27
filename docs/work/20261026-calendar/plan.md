Status: done

# Plan — #9

| AC | Task | Evidence |
|----|------|----------|
| AC-1 list_events via calendarView, params/Prefer, paging, occurrences | `calendar.py` | `test_list_events_request_and_recurring_occurrences` |
| AC-2 naive datetimes use configured tz; range >366 d / inverted rejected pre-request | `_range` | `test_naive_datetimes_*`, `test_bad_range_*` |
| AC-3 get_event body text, attendees+status, organizer, location, joinUrl; id validated | `get_event` | `test_get_event_*` |
| AC-4 search_events client-side, bounded scan, documented | `search_events`, CC | `test_search_*`, schema contract asserts description |
| AC-5 user content only in Envelope, one nonce; injection contained | `_summaries`, `envelope` | `test_injection_stays_inside_envelope` |
| AC-6 GraphError → fixed tool error | `_guard` | `test_graph_error_*`, `test_auth_error_*` |
| AC-7 schema contract | — | `test_schema_contract` |

Single wave; CC-tool-registry calendar section updated in the same change.
