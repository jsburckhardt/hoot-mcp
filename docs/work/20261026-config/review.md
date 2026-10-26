Status: done

# Review findings — issue #3 config

| # | Finding | Resolution |
|---|---------|------------|
| 1 | `enabled_capabilities` added `calendar.write` when flag true | Returns read caps only in v1; flag still parsed onto `Config`; docstring cites ADR-20261026-scope-capability-model rule 7; test asserts `calendar.write` absent with flag true |
| 2 | Timezone error chained `from exc` | `from None`; tests assert `__cause__ is None` and value absent from repr/`__context__` chain for all error paths |
| 3 | Timezone lookup could leak `OSError` | Catch `(ZoneInfoNotFoundError, ValueError, OSError)`; `Australia` added to invalid tz tests |
| 4 | CC-config Interfaces missing bounds/levels | Documented keyring timeout 0.5–60 and log levels DEBUG/INFO/WARNING/ERROR |
| 5 | `client_id` case not normalised | Lowercased |
| 6 | `float()` accepted nan/inf/exponents | Value must match `^\d+(\.\d+)?$` before `float()`; tests for `inf`, `5e0`, `+5` |
| 7 | Unknown capability error echoed input | Message is `unknown capability requested` |
| 8 | Test gaps | Added `tr ue` flag, trailing-newline GUID, `monkeypatch.delenv` of all `HOOT_*` in os.environ test |
| 9 | `_ALL_VARS` defined after use | Moved to top of test module |
| 10 | `ConfigError` subclassed `ValueError` | Now subclasses `Exception` |

| R2 | `\d` accepts non-ASCII digits | `[0-9]` + test with Arabic-Indic digit |
