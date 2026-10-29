# ADR-20261028-multi-account: Named accounts, one server instance per account

- **Status:** Accepted
- **Date:** 2026-10-28
- **Work item:** docs/work/20261028-multi-account (issue #38)
- **Supersedes:** — (extends ADR-20261026-auth-token-storage: one keyring entry per account)

## Context
v0.1 holds exactly one cached account per client id (keyring entry `hoot-mcp` / client id). Users
with several personal Microsoft accounts (e.g. personal and work mailboxes) need each of them
available to an agent, without an agent being able to switch accounts or read the wrong mailbox.

## Decision
We will:
- Add **named accounts**: `hoot login|status|logout --account NAME`, `NAME` matching
  `^[a-z0-9][a-z0-9-]{0,39}$` (full match, no lowercasing). Validation happens in config/CLI and
  again in the store (defence in depth). Invalid names are usage/config errors that never echo the value.
- Store one keyring entry per (client id, account) under service `hoot-mcp`:
  - `«client_id»` — legacy/default account (no `--account`; unchanged from v0.1);
  - `«client_id»:«account»` — named account;
  - `«client_id»/index` — **non-secret** account index: JSON list of names, sorted, unique.
  `:` and `/` occur in neither a GUID nor an account name, so no name can alias the legacy entry,
  the index or another account. The index is maintained inside the same keyring worker call as
  the login save / logout delete; on read, malformed JSON or invalid names are dropped, never trusted.
  The legacy entry is never in the index.
- Bind `hoot serve` to **exactly one** account via `HOOT_ACCOUNT` (unset = legacy entry) for the
  life of the process: only that entry is read; token-refresh write-backs touch only that entry
  (not even the index); a missing entry is `auth_required` naming the account
  (`hoot login --account NAME`). There is **no fallback** to the legacy entry or any other account,
  and `serve` has no `--account` flag. A refresh write-back happens only if the entry still exists
  (checked in the same keyring worker call); after a concurrent `hoot logout` the write is dropped
  and the call fails `auth_required`, so a logged-out account is never resurrected.
  `login`/`logout`/`status` use only `--account`: they neither parse nor validate `HOOT_ACCOUNT`
  (a malformed value cannot break them) so a shell variable cannot silently redirect a sign-in or
  sign-out; when it is set and differs from `--account` they print a stderr warning naming both
  accounts (an invalid value is shown as `(invalid name)`, never echoed).
- `hoot login --account NAME --expect ADDRESS` refuses with `account_mismatch` — storing nothing,
  index unchanged — unless the signed-in `preferred_username` equals `ADDRESS` case-insensitively
  (a missing username is a mismatch).
- `hoot status` without `--account`: if any named account exists, list every known account
  (`(default)` for the legacy entry if present, then indexed names) → signed-in address or
  `not signed in`. No scopes, expiry or token data in the listing. With only the legacy entry it
  prints the v0.1 detailed status (backward compatible). `--account NAME` prints the details.
- Tools take **no** `account` argument.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| `account` tool argument on every tool | One server for all accounts | The LLM (and any prompt injection in mail it reads) chooses the mailbox; one process holds every token; tool schemas change | Breaks least privilege; injected content could pivot to another account |
| One Azure app (client id) per account | Isolation by client id, no code change | Every account needs its own app registration and consent; same keyring/user anyway | Setup cost without a security gain |
| Several accounts inside one MSAL cache entry | MSAL supports it | `logout` of one account rewrites the others; selection logic in the server | Harder to audit; cross-account blast radius on write bugs |
| Enumerate keyring entries instead of an index | No extra entry | Secret Service search is backend-specific; macOS Keychain cannot list by service via `keyring` | Not portable through the `keyring` API |

## Consequences
- Positive: an agent configured with `HOOT_ACCOUNT=work` can never read another mailbox; per-account
  login/logout; v0.1 setups keep working unchanged.
- Negative / trade-offs: one server process per account; the index can go stale if keyring entries are
  edited by hand (`hoot logout --account NAME` cleans it; stale rows show `not signed in`).
  The index read-modify-write is not atomic across processes: two `hoot login --account` runs at the
  same moment can overwrite each other's row. Login mitigates this by re-reading the index after
  writing its entry and merging its name back in (one retry); a row that is still lost — or an index
  that is missing or corrupt — is repaired by the next `hoot login --account NAME` for that name.
  The keyring cannot be enumerated portably, so `hoot status` cannot list named entries the index
  does not know: if the index exists but is unreadable it says so and points to
  `hoot status --account NAME` and `hoot login --account NAME`.
  All entries belong to the same OS user — this is not isolation against same-user processes.
- Follow-ups: none.

## Related
- Core-components: CC-auth, CC-config, CC-cli
- ADRs: ADR-20261026-auth-token-storage, ADR-20261026-scope-capability-model
