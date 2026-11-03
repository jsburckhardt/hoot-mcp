Status: done

# Implementation — #55

- `src/hoot/config.py`: `CalendarRef`, `parse_calendars`, `HOOT_GOOGLE_CALENDARS` → `Config.google_calendars`.
- `src/hoot/google/validation.py`: `calendar_id`.
- `src/hoot/google/client.py`: `calendar_ids` allowlist, `events_url`, `list_events(calendar_id=)`,
  `list_events_many`, `get_event(calendar_id=)`; guard `_calendar_keys` (single decoded segment, canonical encoding).
- `src/hoot/tools/gcal.py`: Google-only superset models, multi-calendar merge, `calendar` input/output,
  `calendar_errors`; `src/hoot/tools/deps.py` passes configured ids.
- Tests: config, guard, client, gcal, registry parity, e2e (two calendars); fixture
  `tests/fixtures/google/calendar/events_page_secondary.json` (synthetic, scrubbed with `scripts/record_fixture.py`).
- Docs: README, ADR-20261102-google-provider amendment, CC-google-client / CC-config / CC-tool-registry,
  threat model T16, overview diagram label, llms.txt, CHANGELOG 0.5.0, version 0.5.0.

## Deviations
- Search with several calendars: when a calendar is capped, matches after the earliest capped calendar's last scanned
  start are dropped (so `scanned_until` continuation is lossless); not spelled out in the issue.
- `get_event` default calendar is `primary` if configured, else the first configured entry (issue: "default primary").
- Only `not_found`/`forbidden` are soft per-calendar errors; e.g. `throttled`/`auth_required` fail the call.
