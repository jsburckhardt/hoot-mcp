Status: done

# Review — #10

## Round 1 (fresh-context reviewer) → resolutions
| # | Sev | Finding | Resolution | Evidence |
|---|---|---|---|---|
| 1 | High | Numbers kept verbatim (coordinates, phones, postal codes) | Numbers fail closed: kept only for `NUMERIC_KEEP` / `*Count`, sensitive keys always `0`; guard flags non-zero lat/lon and ints ≥8 digits | `test_numbers_zeroed_unless_allowlisted`, `test_guard_flags_numbers` |
| 2 | High | Keys kept verbatim (extended-property names) | Key rule (`KEY_RE` + camelCase ≤40 or `GRAPH_KEYS`), others → `keyN`; guard flags violating keys. `request-id`/`client-request-id` are listed Graph keys despite the hyphen | `test_keys_outside_rule_are_renamed`, `test_guard_flags_bad_keys` |
| 3 | Med | `@odata.context` fragment free text | Fragment tokens kept only if Graph segment/property/`Collection`/`microsoft.graph.*`, else `redacted` | `test_odata_context_tokens_redacted` |
| 4 | Med | Timezone reveals location | Every recorded tz → `UTC` unless in `{UTC, Etc/UTC}`; hand-written `Australia/Sydney` fixtures kept (DST tests) | `test_timezones_become_neutral` |
| 5 | High | Denylist optional when recording | Recorder exits 4 (fixed message) if unset/missing/empty; CC documents it as mandatory; tests use a temp file | `test_cli_requires_denylist` |
| 6 | Med | Exact times / outlier dates (birthdays) | Times floored to the hour; dates >2y from median clamped; relative timing within a page kept by design (CC) | `test_timestamps_rounded_and_outliers_clamped` |
| 7 | Med | Migrated fixture ids kept real-shaped base64 bodies | All fixture ids/etags regenerated as `FAKEId0…N`/`FAKEetagN` counters; test constants updated; realistic-id validation moved to a synthetic case in `tests/graph/test_validation.py` | fixture guard, `test_validate_id_ok` |
| 8 | Med | Guard id check too narrow | `id-shape` (≥20-char Outlook-charset run, not FAKE) and `base64` (>40) findings | `test_guard_flags` cases |
| 9 | Med | Error-code regex / structural query values too loose | Closed `ERROR_CODES`; `$select/$expand/$orderby` must be camelCase identifier lists (+asc/desc), `$top/$skip/$count` typed, else `FAKE` | `test_error_codes_closed_set`, `test_structural_query_values` |
| 10 | Med | ASCII-only email regex, no host normalisation | Unicode-aware regex (incl. full-width dots), casefold + IDNA (`encodings.idna`) before allowlist | `test_guard_flags` unicode/punycode cases |
| 11 | Med | Guard only scanned `*.json` | Scans every text file under `tests/fixtures/` (binary skipped) and string literals in `tests/**/fakes.py` | `test_fixture_guard`, `test_fakes_guard`, `test_fakes_literal_scan_catches_leaks` |
| 12 | Low | joinUrl shape lost; example.net disallowed | `@thread.v2`/`@thread.skype` allowed inside teams URLs; joinUrl restored; `example.net` allowed (also `login.microsoftonline.com`, `www.microsoft.com` for auth fakes) | `test_guard_allows` |
| — | — | Unhandled scrub errors could print tracebacks with values | `main()` wraps scrub/guard: exit 5, fixed message | `test_cli_internal_error_is_generic` |

Notes: id-shape heuristic ignores tokens without a digit/padding and runs of ≤12-char word/path parts
(Graph paths, `SECRET-ACCESS-TOKEN-7f3a`-style fakes, form-encoded `$orderby`); longer base64 is still
caught by the `base64` and `real-outlook-id` checks.

## Round 2
No blockers/majors; deviations confirmed safe (scrubber is the first line, guard second). Accepted minors: guard ignores UUIDs in hand-written fakes (recorded output fakes UUIDs); camelCase extension keys ≤40 kept (denylist still applies).
