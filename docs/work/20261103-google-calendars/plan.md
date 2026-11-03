Status: done

# Plan — Google: read configured non-primary calendars (#55)

Research folded in here (design decided in the issue); `research.md` skipped (design fixed by the owner in #55).

## Decisions
- D1 `HOOT_GOOGLE_CALENDARS` (default `primary`): ≤10 `id` / `alias=id`; ids `[A-Za-z0-9][A-Za-z0-9@.#_+\-]{0,253}`
  (leading alnum also rules out `.`/`..` path segments), aliases `[a-z0-9][a-z0-9-]{0,31}`; aliases and ids form one
  namespace (all distinct) so `calendar` input resolves unambiguously. Ignored with a warning for Microsoft.
- D2 Client allowlist (`GoogleClient(calendar_ids=...)`) shared with the transport guard; the guard accepts the
  calendar segment only in canonical once-encoded form (`quote(id, safe='')`), decoded value in the allowlist.
- D3 Concurrency in the client (`list_events_many`, ≤4 at once, one deadline) like `get_labels`.
- D4 Merge: per-calendar cap = `limit` (search: 100); first `limit` of the merge are exact. Search with a capped
  calendar is cut at the earliest capped `scanned_until` so continuation is lossless.
- D5 Soft errors: `not_found`/`forbidden` per calendar → `calendar_errors`; other codes, or all calendars failing,
  fail the call (default config therefore behaves exactly as before).
- D6 Microsoft schemas unchanged: Google-only superset models in `gcal.py`; `get_event` gains `calendar` in/out.
- D7 `get_event` default calendar: `primary` if configured, else the first entry.

## Acceptance criteria → evidence
| AC | Evidence |
|---|---|
| AC-1 default config = primary only, same behaviour | `tests/test_config.py::test_google_calendars_default_primary`, existing `tests/tools/test_gcal.py` unchanged except the new `calendar` field |
| AC-2 config validation, no echo | `tests/test_config.py::test_google_calendars_rejected_without_echo`, `..._ignored_for_microsoft` |
| AC-3 guard rejects unconfigured / encoding tricks | `tests/google/client/test_guard.py::test_calendar_paths_outside_allowlist_blocked` and friends |
| AC-4 encoded exactly once, refused before request | `tests/google/client/test_client.py::test_calendar_id_encoded_exactly_once`, `..._rejected_before_request` |
| AC-5 merged listing, limits, flags, per-calendar errors | `tests/tools/test_gcal.py` multi-calendar tests |
| AC-6 schema contract | `tests/tools/test_google_registry.py::test_microsoft_and_google_publish_compatible_schemas`, `test_schema_contract.py` |
| AC-7 e2e two calendars through real client + guard | `tests/test_google_e2e.py::test_two_calendars_end_to_end_through_client_and_guard` |
| AC-8 docs, v0.5.0 | README "Google calendars", ADR amendment, CCs, threat model T16, CHANGELOG |
