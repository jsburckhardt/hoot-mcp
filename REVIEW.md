# REVIEW.md — how changes are reviewed

Goal: the least human time per change without more reverts. The **change sets the tier,
not the author**: `just risk` classifies a branch from the paths it touches (highest wins;
unknown paths → medium). Any reviewer can raise the tier; nobody lowers it.

## Gates every PR passes (all tiers)
1. `just verify` green in the devcontainer and in CI.
2. Fresh-context agent review; every finding fixed or answered with a reason; ≤2 rounds.
3. Signed commits by the maintainer identity; Conventional Commit title; one issue → one PR.
4. PR template filled: tier, testing evidence, how to revert, look-here.

## Tiers
| Tier | Typical paths | Human approval | Who merges |
|---|---|---|---|
| **Low** | `docs/work/**`, `docs/architecture/overview.md`, CC docs, `README.md`, `llms.txt`, tests/fixtures only | None | Agent, after gates are green; listed in the next status digest |
| **Medium** | Tool logic (`src/hoot/tools/mail.py`, `calendar.py`, `_meta.py`), `graph/query.py`, anything unlisted | Owner approves from the PR summary + look-here lines | Owner |
| **High** | `auth/**`, `tools/registry.py`, `server.py`, `content/**`, `logging.py`, `graph/client.py`, `graph/validation.py`, `config.py`, `pyproject.toml`, `uv.lock`, `.github/**`, `.devcontainer/**`, `justfile`, `scripts/**`, ADRs, `AGENTS.md`, `REVIEW.md` | Owner reviews the diff | Owner |

Rules:
- An agent approval never counts as the owner's.
- New runtime dependency, new Graph scope, any write capability, or anything touching tokens is **high**
  regardless of path.
- Low-tier merges are reversible (`git revert` of the squash commit). If a low-tier merge caused a problem,
  the path moves up a tier here.
- Keep PRs small and avoid long stacks (≤2 open stacked PRs).

## Recurring findings → check, not comment
When review flags the same class twice, fix it at the source (test, lint rule, CC rule) and list it here.

| Class | Enforced by |
|---|---|
| User content outside the Envelope | `build_server` content/Envelope check; tool tests |
| Values echoed in errors | `from None` + leak tests in config/auth/graph |
| Unmapped modules / stale `llms.txt` / work index | `tests/test_llms_txt.py` |
| Raw OData passthrough | typed `Query`; `invalid_input` on dicts |
| URLs/tokens in logs | `RedactionFilter` on all root handlers; quiet HTTP loggers |
| Status columns going stale | work-index test (no status column) |
