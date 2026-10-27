Status: done

# Research — #9 calendar read tools

- Graph v1.0: `GET /me/calendarView?startDateTime=…&endDateTime=…` expands recurring series into `occurrence`/`exception`
  instances (needs `Calendars.Read`); supports `$select`, `$top`, `$orderby`, paging via `@odata.nextLink`.
- `Prefer: outlook.timezone` controls the zone of returned `start`/`end`; `outlook.body-content-type="text"` returns a text body.
- Events do not support `$search`; `$filter` with `contains(subject,…)` is unreliable/unsupported on calendarView → client-side search.
- Constraints: CC-sanitiser (one Envelope, one nonce per response), CC-graph-client (`Query`, `validate_range` ≤366 d,
  `validate_id`), CC-tool-registry (typed models, `extra="forbid"`, `content=True`).
- Risk: `deps.py` lands with mail (#8) → factory typed against a local Protocol; `deps=None` must keep the stdio
  test server tool-less.
