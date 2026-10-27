# CC-fixtures: Test fixture policy and recorder

- **Status:** Draft
- **Type:** cross-cutting concern
- **Owns paths:** `tests/fixtures/**`, `scripts/record_fixture.py`, `tests/test_record_fixture.py`
- **Related ADRs:** ADR-20261026-untrusted-content, ADR-20261026-errors-logging

## Purpose
Keep Graph fixtures shape-faithful to real responses while guaranteeing that no personal data (the
owner's mailbox or anyone in it) is ever committed. A separate CC (not CC-graph-client) because the
policy applies to every fixture, recorded or hand-written, for every tool.

## Touch triggers
New work touches this component if it:
- adds or changes any file under `tests/fixtures/`
- records a payload from the live account
- adds a Graph field whose values are enum-like (allowlist) or a new well-known URL host

## Rules
- Fixtures are **synthetic**: either hand-written with obviously fake data or produced by
  `scripts/record_fixture.py` from a live payload. Raw live output MUST NOT touch disk: pipe it
  straight into the recorder; the recorder only writes the scrubbed result to stdout.
- The recorder is stdlib-only, **deterministic** (same input → same output) and **idempotent**
  (`scrub(scrub(x)) == scrub(x)`); it runs the guard on its own output and refuses (exit 3,
  count only, no values) on any finding. Bad JSON → exit 2 with a fixed message.
- Kept verbatim: JSON keys, structure (dict/list shape), booleans, numbers, `null`, empty strings,
  `@odata.type` (`#microsoft.graph.*` only), IANA/Windows timezone names under `timeZone`/
  `originalStartTimeZone`/`originalEndTimeZone` (else `UTC`), Graph error `code`s matching the
  error-code pattern, well-known folder names, and enum-like values **only if in the explicit
  allowlist** (`ENUMS` in the script: `type`, `showAs`, `response`, `contentType`, `importance`,
  `sensitivity`, `locationType`, `uniqueIdType`, `inferenceClassification`,
  `onlineMeetingProvider`, `flagStatus`, `wellKnownName`). Unknown enum values are replaced.
- Replaced with deterministic fakes (same real value → same fake within one payload; counters skip
  numbers already used by fakes in the input):
  | Input | Fake |
  |---|---|
  | ids (`id`, `*Id`, `changeKey`, `iCalUId`, Outlook-id shapes, non-structural Graph URL path segments, OData-context literals) | `FAKEId000…N` — same length, trailing `=` kept, base64 charset |
  | emails / `address` | `userN@example.com` |
  | `name`, `emailAddress.displayName` | `Person N` |
  | `subject` | `Subject N` |
  | `content`, `bodyPreview`, `preview`, `message` | `Lorem ipsum dolor sit amet N.` (HTML-wrapped if the input had tags) |
  | location `displayName` / other `displayName` | `Location N` / `Name N` |
  | `joinUrl`, `joinWebUrl`, `onlineMeetingUrl` | `https://example.com/meet/N` |
  | other URLs (non-Graph) | `https://example.com/link/N` |
  | UUIDs (request ids) | `00000000-0000-4000-8000-00000000000N` |
  | `@odata.etag` | `W/"FAKEetagN"` |
  | any other string | `Text N` (fail closed) |
- Graph URLs (`@odata.nextLink`/`deltaLink`/`context`): scheme+host kept, structural path segments
  kept (allowlist), other segments faked as ids/emails; `$top/$skip/$select/$orderby/$count/$expand`
  kept when structural; `$skiptoken`/`$deltatoken` → `FAKEskiptokenN`; `startDateTime/endDateTime`
  shifted; other `$` params → `FAKE`; unknown params dropped; fragment literals faked.
- ISO timestamps / dates are shifted by a whole number of weeks so the earliest one lands in the
  week of Monday 2026-01-05: durations, ordering, weekday and time-of-day are preserved; sentinel
  years (<1900, ≥9000, e.g. `0001-01-01`) are kept. Shifting is per payload, so pages recorded
  separately may need the same anchor reviewed by hand.
- The **fixture guard** (`tests/test_record_fixture.py`) scans every string and key of
  `tests/fixtures/**/*.json` (URL-decoded) and fails on: emails outside `example.com`,
  `example.org`, `contoso.com` (and their subdomains); hotmail/outlook/live/gmail/msn domains;
  phone-number shapes; URLs whose host is not `example.com`/`example.org`/`graph.microsoft.com`/
  `teams.microsoft.com`; real Outlook id shapes (`AQMk`/`AAMk` + ≥36 chars); and any term from
  the optional owner-local denylist.
- Owner identifiers are **never committed**. The owner/agent sets `HOOT_FIXTURE_DENYLIST=<path>` to a
  local file (one term per line, `#` comments) outside the repo; the guard and the recorder load it
  when present.
- Hand-written fakes for ids SHOULD start with `FAKE`; short placeholder ids (below the guard
  threshold) are tolerated.
- Keys are kept: before committing a recorded fixture, review it for personal data in **keys**
  (e.g. extended-property names); the guard scans keys too.

## Interfaces
- `scrub(payload) -> payload`, `find_personal_data(obj, denylist=()) -> list[str]` (finding kinds,
  never values), `load_denylist(environ=None) -> list[str]` in `scripts/record_fixture.py`.
- `just record-fixture` — stdin JSON → stdout fixture.

## Live recording (owner-run only)
Inside the devcontainer, after `just live login`, the owner runs a one-off GET through the dev
keyring and pipes it into the recorder; nothing unscrubbed is written:
```
export HOOT_FIXTURE_DENYLIST=~/.config/hoot/denylist.txt   # local, never committed
addr="$(bash .devcontainer/dev-keyring.sh)"
DBUS_SESSION_BUS_ADDRESS="$addr" uv run --locked python - <<'PY' \
  | just record-fixture > tests/fixtures/graph/mail/new_fixture.json
import asyncio, json
from hoot.config import load_config
from hoot.tools.deps import make_deps
async def main() -> None:
    deps = make_deps(load_config())
    try:
        print(json.dumps(await deps.graph.get("/me/mailFolders")))
    finally:
        await deps.aclose()
asyncio.run(main())
PY
```
Then review the diff by eye and run `just verify`. Agents never run this (no live access).

## Testing
`just test` — unit + seeded property tests (random emails/names/URLs/ids/phones at any depth) and
the guard over every fixture.

## Exceptions
- Deviations require an ADR update approved by the owner.
