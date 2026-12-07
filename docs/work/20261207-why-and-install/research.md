Status: done

# #43 + #44 Research

## #43 — why hoot exists
- README already has `## Why` (risk-reduction bullets). Missing: the owner's motivation (distrust of existing mail
  MCP servers: unaudited, broad scopes, opaque code, often third-party hosted), the name origin (h**oo**tmail,
  outl**oo**k, g**oo**gle), and "one server per account" as a principle (it lives only under Multiple accounts).
- Microsoft consent screen labels a self-registered app "unverified" (no publisher verification). Users may read
  this as a red flag; for a personal own-app registration it is expected. What actually matters: app name is
  yours and permissions match the requested scopes.
- `llms.txt` summary (blockquote) has no why.

## #44 — install-from-source script
- Release assets (`.github/workflows/release.yml`): `hoot_mcp-VERSION.tar.gz`, `hoot_mcp-VERSION-*.whl`,
  `requirements.lock` (hash-pinned, `just export-lock`), `SHA256SUMS` (3 lines). Tag regex in CI:
  `^v[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$`; the script uses the issue's looser
  `^v[0-9]+\.[0-9]+\.[0-9]+([a-z0-9.]*)?$` (still no `/`, `..`-only, spaces or shell metacharacters).
- Manual consumer steps already in `docs/release.md` and README; the script codifies them.
- Signed tags are advisory only (free private repo, no tag rulesets — docs/release.md), so the tag check warns.
- Dockerfile installs apt packages unpinned as an accepted gap (ADR devcontainer-only-execution amendment #29);
  shellcheck via the same apt line follows the existing pattern (simplest; no extra pinned-binary machinery).
- Ownership: `scripts/**` is high tier in REVIEW.md; CC-ci owns `docs/release.md` (consumer path) so it owns
  `scripts/install.sh`. CC-dev-environment owns devcontainer/justfile; ADR justfile-command-surface lists recipes.
- `tests/test_llms_txt.py`: links in llms.txt must resolve; no rule for scripts, but llms.txt should list them.

## Risks
- Script runs on user hosts: must not use sudo, `curl | sh`, or interpolate unvalidated input into paths/API URLs.
- Partial installs: a failed run must not leave a prefix that a re-run mistakes for complete.
