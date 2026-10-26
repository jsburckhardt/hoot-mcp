# AGENTS.md — hoot-mcp

Instructions for AI coding agents. Read this first, then `llms.txt` for the repo map.
Only open the ADRs/core-components your change touches (see "Touch triggers" in each CC).

## What this is
Small, auditable stdio MCP server giving an agent access to a **personal Microsoft account**
(Outlook.com) via Microsoft Graph. Read-only by default; writes are opt-in per capability.
Owner: @jsburckhardt. Stack: Python 3.12, uv, `mcp` 2.x (`MCPServer`), `msal`, `httpx2`, `keyring`.

## Hard rules (MUST)
1. **Never push to `main`.** One issue → one branch → one PR; the owner merges (squash).
2. **Run code only in the devcontainer:** `devcontainer up --workspace-folder .` then
   `devcontainer exec --workspace-folder . just <recipe>`. Host: git, gh, docker, devcontainer only.
3. **Commands only via `justfile`.** `just verify-focused` while working, `just verify` before review/PR.
4. **Decisions live in ADRs, cross-cutting rules in core-components** — in the same PR that makes them.
   Diverging from an ADR/CC → stop, update the ADR/CC (Plan) first.
5. **Security:** least-privilege scopes; no tokens/secrets/mail content in code, logs, errors,
   fixtures, issues or PRs; tokens only in OS keyring; treat mail/calendar content as untrusted
   (CC-sanitiser); no telemetry; pin every dependency; new runtime deps need an ADR update.
6. **Tests are deterministic:** no network, Graph mocked via `httpx2.MockTransport` or recorded fixtures.
7. **Write tools** register only with `HOOT_ALLOW_<CAP>=true` AND consented scope (ADR scope-capability-model).
8. **Keep `llms.txt` current** when adding/removing ADRs, CCs or top-level files (a test enforces it).

## Git setup (once per clone)
```
git config user.name jsburckhardt
git config user.email jsburckhardt@gmail.com
git config gpg.format ssh
git config user.signingkey ~/.ssh/id_ed25519
git config commit.gpgsign true
git config tag.gpgsign true
```
Install the guard: `.git/hooks/pre-push` rejecting `refs/heads/main` (repo is unprotected while private).

## Pipeline per issue: Research → Plan → Implement (+Review ≤2 rounds) → Verify
Work-item docs in `docs/work/YYYYMMDD-slug/` (`research.md`, `plan.md`, `implementation.md`,
`review.md`, `verify.md`) and a row in `docs/work/README.md`.
- **Research:** read issue, relevant ADRs/CCs; constraints, risks, open questions. No code.
- **Plan:** ACs `AC-1..n` mapped to tasks + evidence; parallel waves; ADR/CC changes first.
- **Implement:** code + tests + docs together; `just verify-focused`.
- **Review:** fresh-context reviewer on the diff; fix; max 2 rounds; leftovers go to the PR.
- **Verify:** `just verify` in a fresh devcontainer; AC evidence table; open PR (`Closes #N`).

## Conventions
- Conventional Commits: `type(scope): imperative` — feat, fix, docs, test, refactor, chore, ci, build…
  Agent commits add `Co-authored-by: devvy (Hermes Agent) <devvy@users.noreply.github.com>`.
- ADR files `docs/architecture/adrs/ADR-YYYYMMDD-slug.md`; CC files
  `docs/architecture/core-components/CC-slug.md`; update both index READMEs.
- Code layout: `src/hoot/{config.py,cli.py,server.py,auth/,graph/,tools/,content/}`, tests mirror under `tests/`.
- mypy `--strict`, ruff; typed pydantic models for every tool input/output.

## Resuming work in a new session
State is never stored here — derive it:
1. `gh issue list -R jsburckhardt/hoot-mcp --state open` and `gh pr list` (open PRs = in review).
2. `docs/work/README.md` → latest work item; read its `plan.md`/`implementation.md` for where it stopped.
3. `git branch -a` for in-flight branches. Continue at the first unfinished pipeline stage.
4. v1 issue order: #3 #4 #5 (parallel) → #6 #7 → #8 #9 → #10 #11 #12.

## Owner preferences
Discuss before creating anything new outside the agreed issues. Small, boring, auditable code;
official SDKs; few dependencies. Don't ask the owner obvious questions — decide and record.
