Closes #

## Summary
<!-- what and why, 2-4 bullets -->

## Risk tier
<!-- copy the `risk-tier: …` line from CI (`ci / verify` log) or `just risk`; raise it if warranted (REVIEW.md) -->

## Escalation checklist (any ticked → high)
- [ ] Adds/changes Graph scopes, write capability or `HOOT_ALLOW_*`
- [ ] Touches tokens, keyring, auth or secrets handling
- [ ] Adds/changes a runtime dependency
- [ ] Removes a test or relaxes an assertion
- [ ] Deletes/renames files outside `docs/work/`

## Look here
<!-- the 1-3 spots a human should read (file:line + why) — required for every tier -->

## Testing evidence
<!-- `just verify` result, new/changed tests, live checks (metadata only — never real mail/calendar content) -->

## How to revert
<!-- usually: revert the squash commit; note data/config/keyring/consent side effects if any -->

## Review
<!-- rounds, findings → resolutions (docs/work/<item>/review.md) -->

## Merge
<!-- low tier only: merged by agent because CI risk-tier=low and checklist clear. Otherwise: owner. -->
