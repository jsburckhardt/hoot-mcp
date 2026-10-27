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
  count only, no values) on any finding. Bad JSON → exit 2; no denylist → exit 4; any internal
  error → exit 5. Every message is fixed text; input values are never echoed.
- Kept verbatim: structure (dict/list shape), booleans, `null`, empty strings,
  `@odata.type` (`#microsoft.graph.*` only), Graph error `code`s in the closed `ERROR_CODES` set,
  well-known folder names, and enum-like values **only if in the explicit allowlist** (`ENUMS` in the script: `type`, `showAs`, `response`, `contentType`, `importance`,
  `sensitivity`, `locationType`, `uniqueIdType`, `inferenceClassification`,
  `onlineMeetingProvider`, `flagStatus`, `wellKnownName`). Unknown enum values are replaced.
- **Keys** are kept only if they match `^[@$A-Za-z][A-Za-z0-9_.@]*$` AND are camelCase ≤40 chars
  (`^[a-z][A-Za-z0-9]{0,39}$`), or are in `GRAPH_KEYS` (Graph property/annotation names from the
  fixtures and the v1.0 message/event/mailFolder/error resources; the only hyphenated entries are
  Graph's own `request-id`/`client-request-id`). Any other key becomes `keyN` (same key → same
  fake). Extended-property names and other free-text keys therefore never survive.
- **Numbers** fail closed: kept only under `NUMERIC_KEEP` keys (`size`, `sizeInBytes`,
  `reminderMinutesBeforeStart`, `sequence`, `interval`, `dayOfMonth`, `month`,
  `numberOfOccurrences`, `index`, `@odata.count`) or keys ending in `Count`; everything else,
  and always `latitude`/`longitude`/`altitude`/`accuracy`/`altitudeAccuracy`/`postalCode`/
  `*phone*`, becomes `0` (`0.0` for floats).
- **Timezones** under `timeZone`/`originalStartTimeZone`/`originalEndTimeZone` become `UTC` unless
  already in the neutral set `{UTC, Etc/UTC}`: a recorded timezone reveals where the owner lives.
  Hand-written fixtures may use a real zone (e.g. `Australia/Sydney`) when a test needs DST
  behaviour; that is test data, not a recording.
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
  kept (allowlist), other segments faked as ids/emails; `$select`/`$expand` kept only as
  comma-separated camelCase identifiers (`a/b` paths allowed), `$orderby` likewise plus ` asc`/
  ` desc`, `$top`/`$skip` digits, `$count` `true|false` — else `FAKE`; `$skiptoken`/`$deltatoken` →
  `FAKEskiptokenN`; `startDateTime/endDateTime` shifted; other `$` params → `FAKE`; unknown params
  dropped. In the `@odata.context` fragment, quoted literals are faked and every other token is
  kept only if it is a `GRAPH_SEGMENTS` entry, a `GRAPH_KEYS` property, `Collection` or
  `microsoft.graph.*`, else replaced with `redacted`.
- ISO timestamps / dates: dates more than 2 years from the payload's median date are clamped to
  the median (birthdays, account-creation dates); times are floored to the hour (format and
  offset kept); then everything is shifted by a whole number of weeks so the earliest date lands
  in the week of Monday 2026-01-05. Ordering and weekday are preserved; sub-hour timing is lost.
  Sentinel years (<1900, ≥9000, e.g. `0001-01-01`) are kept. **By design, relative timing within
  one payload (page) is kept** so tools see realistic spacing; shifting is per payload, so pages
  recorded separately may need the same anchor reviewed by hand.
- The **fixture guard** (`tests/test_record_fixture.py`) scans every text file under
  `tests/fixtures/` (any extension; binary files skipped; JSON parsed, other files as text) and
  every string literal in `tests/**/fakes.py`. Strings are URL-decoded and fail on: emails outside
  `example.com`/`.org`/`.net`, `contoso.com` (and subdomains) — the email regex is Unicode-aware
  and hosts are casefolded and IDNA-normalised (`encodings.idna`, full-width dots included) before
  the allowlist check; `@thread.v2`/`@thread.skype` inside `teams.microsoft.com` URLs is not an
  email; hotmail/outlook/live/gmail/msn domains; phone-number shapes; URLs whose host is not
  `example.com`/`.org`/`.net`, `graph.microsoft.com`, `teams.microsoft.com`,
  `login.microsoftonline.com`, `www.microsoft.com`; real Outlook ids (`AQMk`/`AAMk` + ≥36);
  **id shapes** — any ≥20-char run of the Outlook-id charset (`A-Za-z0-9+/_-`, `=` padding) that
  does not start with `FAKE`, contains a digit or padding, and is not a UUID or a run of short
  (≤12) word/path parts; any base64 run >40 chars not starting with `FAKE`; and any term from the
  owner-local denylist. In JSON it also fails on keys outside the key rule, non-zero
  `latitude`/`longitude`/`lat`/`lon`/`lng`, and any integer with ≥8 digits.
- Owner identifiers are **never committed**. The owner sets `HOOT_FIXTURE_DENYLIST=<path>` to a
  local file (one term per line, `#` comments) outside the repo. It is **mandatory for recording**:
  the recorder refuses (exit 4, fixed message) when the variable is unset or the file is missing
  or has no terms. The guard test loads it when present; unit tests point it at a temp file.
- All fixture ids are `FAKE`-prefixed counter fakes (`FAKEId000…N`). Tests of id validation with
  realistic Outlook-shaped strings live in unit tests as synthetic literals, never in fixtures.

## Interfaces
- `scrub(payload) -> payload`, `find_personal_data(obj, denylist=()) -> list[str]` (finding kinds,
  never values), `load_denylist(environ=None) -> list[str]` in `scripts/record_fixture.py`.
- `just record-fixture` — stdin JSON → stdout fixture.

## Live recording (owner-run only)
Inside the devcontainer, after `just live login`, the owner runs a one-off GET through the dev
keyring and pipes it into the recorder; nothing unscrubbed is written:
```
export HOOT_FIXTURE_DENYLIST=~/.config/hoot/denylist.txt   # mandatory; local, never committed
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
