Status: done

# #10 Recorded Graph fixtures and redaction policy
Research folded in (`research.md` skipped: policy/test-only change, no new runtime deps). Decision: a new
CC-fixtures rather than extending CC-graph-client, because the policy spans every fixture and tool.
Constraint: agents have no live access, so the recorder must scrub in-process and never write raw data.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | CC-fixtures defines the policy (keep/replace tables, timestamps, URLs, denylist) | `docs/architecture/core-components/CC-fixtures.md` |
| AC-2 | `scripts/record_fixture.py` (stdlib) stdin → stdout, deterministic, self-guarding; `just record-fixture` | CLI tests |
| AC-3 | Scrubber tests: policy sample, determinism, idempotence, 200-seed property test | `tests/test_record_fixture.py` |
| AC-4 | Fixture guard over `tests/fixtures/**/*.json`; denylist via `HOOT_FIXTURE_DENYLIST` | parametrised guard test |
| AC-5 | Existing fixtures migrated (real-shaped `AQMk`/`AAMk` ids → `FAKE…`, `example.net` → `example.org`, joinUrl `%40`) | suite green, no assertion relaxed |
| AC-6 | REVIEW.md finding class + guard test listed high (`risk.py`) | REVIEW.md, `tests/test_risk.py` |
| AC-7 | llms.txt, AGENTS.md, CC index updated | `tests/test_llms_txt.py` |
