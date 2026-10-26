# Review — #2 (round 1 of max 2)

0 blockers, 8 major, 6 minor — all resolved:

| # | Finding | Resolution |
|---|---|---|
| 1 | Sync MSAL blocks loop | `to_thread` + lock (auth ADR, CC-auth) |
| 2 | Source of granted scopes | MSAL result `scope`, never decode tokens |
| 3 | Consent persists after flag off | Over-scope detection disables writes; revoke link |
| 4 | Logged-out / stale tool list | Reads always registered → `auth_required`; writes gated; fixed per process |
| 5 | Input injection (IDs, $search, OData) | Validation/encoding rules in CC-graph-client |
| 6 | Wheel deps not pinned | Hash-pinned `requirements.lock` per release |
| 7 | httpx2/msal logs leak URLs | Loggers forced to WARNING; no full URLs |
| 8 | Keyring hang / D-Bus / Windows size | Timeout, D-Bus env doc, Linux+macOS supported |
| 9 | nextLink check weak | https + /v1.0 prefix + page cap |
| 10 | Missing error codes | forbidden, timeout; MSAL errors → auth_required |
| 11 | v1 calendar-write flag | Accepted, inert, status warns |
| 12 | Envelope placement | Field list; notice once per response |
| 13 | Speculative mail row | Removed; pattern kept as rule 8 (owner requirement) |
| 14 | Unevidenced versions | uv tree evidence in research.md |
