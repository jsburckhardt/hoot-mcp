Status: done

# Implementation — #10
- `scripts/record_fixture.py`: `Scrubber` (pre-scan collects used fake numbers + earliest date; walk
  classifies each string leaf by key/shape, fail-closed default `Text N`), `find_personal_data` guard,
  `load_denylist`, `main` (exit 2 bad JSON, exit 3 guard findings; never echoes input).
- Timestamps: whole-week shift anchoring the earliest date's week to Monday 2026-01-05 — preserves
  weekday/time-of-day and makes the scrub idempotent (a fixed offset would shift twice).
- `tests/test_record_fixture.py`: guard over all fixtures, guard positive/negative cases, policy sample,
  determinism/idempotence/no-mutation, 200 seeded property cases, CLI.
- Fixtures: mail ids `AQMkADAwATM0…`/`AAMkAGVmMDEz…` → `FAKE…` (same length; `tests/tools/test_mail.py`
  constants updated), `example.net` → `example.org`, event joinUrl no longer embeds `%40thread.v2`.
- Governance: `just record-fixture`, CC-fixtures + index, llms.txt, AGENTS.md, REVIEW.md row, `risk.py`
  treats `tests/test_record_fixture.py` as a high guard test.
- Open: no `hoot` subcommand for raw GETs; live recording uses the documented owner-run snippet.
