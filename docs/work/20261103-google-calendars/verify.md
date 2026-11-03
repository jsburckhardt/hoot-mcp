# Verify — Google non-primary calendars (#55)

Status: done

- `just verify` (devcontainer) green after review round 1: format, lint, types, `uv lock --check`,
  build; **1719 tests passed**.
- New tests: alias `primary` / alias = id rejected without echo; non-`GraphError` cancels sibling
  calendar requests and re-raises; `scanned_until` from the last parseable start (and null when none);
  cross-calendar de-duplication keeps the first configured calendar.
- Pending: live check of %23/%40 ids after release (e.g. a holiday calendar `…#holiday@group.v.calendar.google.com`
  read through the transport guard against the real API).
