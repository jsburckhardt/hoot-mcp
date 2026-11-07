# AGENTS.md — hoot-mcp

Instructions for AI coding agents. Read this first, then `llms.txt` for the repo map and
`docs/architecture/overview.md` for the component and sequence diagrams, and
`docs/threat-model.md` before changing anything security-relevant (keep it current).
Only open the ADRs/core-components your change touches (see "Touch triggers" in each CC).

## What this is
Small, auditable stdio MCP server giving an agent access to a **personal Microsoft account**
(Outlook.com, via Microsoft Graph) or a **Google account** (Gmail + Google Calendar; `HOOT_PROVIDER=google`). Read-only by default; writes are opt-in per capability.
Owner: @jsburckhardt. Stack: Python 3.12, uv, `mcp` 2.x (`MCPServer`), `msal`, `httpx2`, `keyring`.

## Hard rules (MUST)
1. **Never push to `main`.** One issue → one branch → one PR (squash). Who approves/merges is set by the risk
   tier from `just risk` — see `REVIEW.md` (low: agent merges after gates; medium/high: owner).
2. **Run code only in the devcontainer:** `devcontainer up --workspace-folder .` then
   `devcontainer exec --workspace-folder . just <recipe>`. Host: git, gh, docker, devcontainer only.
3. **Commands only via `justfile`.** `just verify-focused` while working, `just verify` before review/PR.
4. **Decisions live in ADRs, cross-cutting rules in core-components** — in the same PR that makes them.
   Diverging from an ADR/CC → stop, update the ADR/CC (Plan) first.
5. **Security:** least-privilege scopes; no tokens/secrets/mail content in code, logs, errors,
   fixtures, issues or PRs; tokens only in OS keyring; treat mail/calendar content as untrusted
   (CC-sanitiser); no telemetry; pin every dependency; new runtime deps need an ADR update.
6. **Tests are deterministic:** no network; Graph and Google mocked via `httpx2.MockTransport`. Fixtures follow CC-fixtures:
   synthetic, scrubbed via `just record-fixture`, checked by the fixture guard test.
7. **Write tools** register only with `HOOT_ALLOW_<CAP>=true` AND consented scope (ADR scope-capability-model).
8. **Keep `docs/architecture/overview.md` diagrams current** when a PR changes components, trust boundaries or
   the login/serve/tool-call flows (Mermaid; render-check with `docker run --rm -v $PWD:/data minlag/mermaid-cli`).
9. **Keep `llms.txt` current.** A test enforces that its ADR/CC links match the files on disk, every local link resolves, and every `src/hoot` module is owned by a CC and listed.

## Git setup (once per clone)
Commits are authored by the maintainer's identity and **SSH-signed** (repo-local config, never global):
```
git config user.name  "<maintainer>"
git config user.email "<maintainer email>"
git config gpg.format ssh
git config user.signingkey <path to signing key>
git config commit.gpgsign true
git config tag.gpgsign true
```
Check: `git log -1 --format=%G?` prints `G`.
Install the guard: `.git/hooks/pre-push` rejecting `refs/heads/main` (repo is unprotected while private).

## Pipeline per issue: Research → Plan → Implement (+Review ≤2 rounds) → Verify
Work-item docs in `docs/work/YYYYMMDD-slug/` (`research.md`, `plan.md`, `implementation.md`,
`review.md`, `verify.md`) and a row in `docs/work/README.md`. Each file starts with
`Status: done | in-progress | skipped (reason)`; a missing file means the stage has not started.
Small docs-only changes may fold Research into `plan.md` (mark `research.md` as skipped there);
Review and Verify are always required.
- **Research:** read issue, relevant ADRs/CCs; constraints, risks, open questions. No code.
- **Plan:** ACs `AC-1..n` mapped to tasks + evidence; parallel waves; ADR/CC changes first.
- **Implement:** code + tests + docs together; `just verify-focused`.
- **Review:** fresh-context reviewer on the diff; fix; max 2 rounds; leftovers go to the PR.
- **Verify:** `just verify` in a fresh devcontainer; AC evidence table; open PR (`Closes #N`).

## Live testing (real Microsoft account)
Inside the devcontainer only: `export HOOT_CLIENT_ID=<owner's app client id>` then `just live login` (device code),
`just live status`, `just live serve`. Uses an isolated dev keyring (CC-dev-environment); never the host keyring.
Never commit the client ID, tokens or any real mail/calendar data; recorded fixtures only via `just record-fixture` (CC-fixtures).

## Conventions
- Conventional Commits: `type(scope): imperative` — feat, fix, docs, test, refactor, chore, ci, build…
  Agent commits add `Co-authored-by: devvy (Hermes Agent) <devvy@agents.invalid>`.
- ADR files `docs/architecture/adrs/ADR-YYYYMMDD-slug.md`; CC files
  `docs/architecture/core-components/CC-slug.md`; update both index READMEs.
- Code layout (each module is owned by one core-component; see its "Owns paths"):
  `src/hoot/{cli.py, config.py, logging.py, server.py, auth/, graph/, google/, tools/, content/}`
  (`google/`: `client.py` + `validation.py` → CC-google-client, `oauth.py` + `loopback.py` → CC-google-auth;
  Google tools `tools/{gmail,gmail_mark,gmail_move,gcal}.py` → CC-tool-registry; opt-in Microsoft writes
  `tools/{mail_mark,mail_move}.py` → CC-tool-registry).
  Tests mirror under `tests/`.
- **Every PR that adds/removes a module, ADR or CC updates `llms.txt`, this layout, and the owning CC's
  "Owns paths".** `tests/test_llms_txt.py` fails if a `src/hoot` module is unowned or missing from `llms.txt`.
- mypy `--strict`, ruff; typed pydantic models for every tool input/output.

## Resuming work in a new session
State is never stored here — derive it:
1. `gh issue list --state open` and `gh pr list` (open PR = in review; merged PR = done).
2. Sequencing and dependencies: tracking issue #16 (`gh issue view 16`).
3. `docs/work/README.md` → work-item folder → first stage file not `Status: done`.
4. `git branch -a` for in-flight branches. Continue at the first unfinished pipeline stage.

## Maintainer preferences
Discuss before creating anything new outside the agreed issues. Small, boring, auditable code;
official SDKs; few dependencies. Don't ask the owner obvious questions — decide and record.
