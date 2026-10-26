Status: done

# Implementation — #9

- `src/hoot/tools/calendar.py`: `calendar_tools(deps)` factory → `list_events`, `get_event`, `search_events`.
- `src/hoot/tools/registry.py`: `calendar.read` gets `factories=(calendar_tools,)`.
- `tests/tools/test_calendar.py`, `tests/fixtures/graph/calendar/*.json` (fictional contoso data modelled on Graph docs);
  `tests/tools/test_registry.py::test_table_shape` updated for the wired factory.
- `CC-tool-registry.md`: calendar tools section.

## Deviations
- `deps=None` → factory returns no tools (keeps `python -m hoot.server` / fakes-based tests tool-less).
- search scans ≤100 occurrences: `GraphClient.paginate` caps collected items at 100; exposed as `scanned`/`scan_capped`.
- Envelope keys are index-prefixed because `build_server` requires a top-level `Envelope` field.

## To verify live
- calendarView `$orderby=start/dateTime` with `$top=50` on personal accounts; nextLink shape.
- `onlineMeeting.joinUrl` present for Skype/Teams consumer meetings (may be null; `onlineMeetingUrl` is legacy).
- `Prefer` with IANA zone names accepted for outlook.com (docs list Windows and IANA).
