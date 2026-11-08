# ADR-20261026-scope-capability-model: Least-privilege scopes and capability-gated tools

- **Status:** Accepted
- **Date:** 2026-10-26
- **Work item:** docs/work/20261026-runtime-architecture (issue #2)
- **Supersedes:** —

## Context
Write features (calendar writes in v2, later mail actions) must be impossible unless the owner explicitly opts in, and the app must never hold more permissions than enabled features need.

## Decision
We will model features as **capabilities**, each mapping to Graph scopes and tools:

| Capability | Flag | Scopes | Tools | Version |
|---|---|---|---|---|
| `mail.read` | always on | `Mail.Read` | list_folders, list_messages, get_message, search_messages | v1 |
| `calendar.read` | always on | `Calendars.Read` | list_events, get_event, search_events | v1 |
| `calendar.write` | `HOOT_ALLOW_CALENDAR_WRITE=true` | `Calendars.ReadWrite` | create/update/delete_event, respond_event | v2 |
| `mail.mark` | `HOOT_ALLOW_MAIL_MARK=true` | `Mail.ReadWrite` (replaces `Mail.Read`) | mark_read | v0.3.0 (ADR-20261029-mail-mark) |

Plus `offline_access` for refresh tokens (`openid`/`profile` are added by MSAL).
Rules:
1. `hoot login` requests exactly the union of scopes of enabled capabilities.
2. **Read capabilities** (v1) are always registered; if not logged in, their tools return `auth_required`.
3. **Write capabilities** register their tools **iff** the flag is `true` **and** the granted scopes (see auth ADR) include the required scope at server start. Otherwise the tools never exist (not refused at call time).
4. The tool set is fixed for the process lifetime (no `tools/list_changed`); restart the server after `hoot login`.
5. Consent persists after a flag is turned off. Token requests always ask only for currently enabled scopes; if granted scopes **exceed** enabled ones, `hoot status` warns and the server registers no write tools. Users revoke old consent at https://account.live.com/consent/Manage.
6. Flags accept only `true`/`false` (case-insensitive); anything else is a config error.
7. v1 accepts `HOOT_ALLOW_CALENDAR_WRITE` for forward compatibility, but it has no effect and `hoot status` warns.
8. Future capabilities (e.g. mail actions) follow the same pattern — one `HOOT_ALLOW_<CAPABILITY>` flag and scope set each — added by updating this ADR.

## Alternatives
| Option | Pros | Cons | Why rejected |
|---|---|---|---|
| Register all tools, refuse at call time | Simpler | Agent sees/attempts write tools | Not least privilege |
| Request all scopes up front | One consent | Over-privileged token | Violates least privilege |
| Calendars.ReadBasic for reads | Even less | No body/attendees | Feature needs Calendars.Read |

## Consequences
- Positive: Write tools are invisible unless doubly opted-in; over-scoped consent is detected and disables writes.
- Negative / trade-offs: Re-login needed when toggling capabilities.
- Follow-ups: Contract test: write tools absent unless flag AND scope (#7).

## Amendments
- 2026-10-26 (#7): for the over-scope check (granted ⊆ enabled scopes), the OIDC scopes `openid`, `profile`,
  `email` and `offline_access` are ignored — MSAL adds them itself. Scopes are compared after strip + lower-case
  and removal of the `https://graph.microsoft.com/` and `00000003-0000-0000-c000-000000000000/` prefixes.
- 2026-10-29 (#40, ADR-20261029-mail-mark): `mail.mark` is the first enabled write capability.
  Rule 1 refined: a scope implied by another requested one is dropped (`Mail.ReadWrite` replaces
  `Mail.Read`); the over-scope check still allows every scope of enabled capabilities. Rule 2: mail
  read tools register with either `Mail.Read` or `Mail.ReadWrite`. Rule 3: a flagged write whose scope
  is missing logs one WARNING naming `hoot login --account NAME`, and silent refresh requests only
  granted scopes so reads keep working. Write tools must declare MCP annotations (`readOnlyHint=false`).
  Rule 7 (calendar write inert) is unchanged.
- 2026-11-02 (#42, proposed — ADR-20261102-google-provider): capabilities gain a per-provider scope column (Google: `gmail.readonly`, `calendar.events.readonly`, `gmail.modify` replacing `gmail.readonly` for `mail.mark`); rules 1–8 unchanged per provider. Takes effect when that ADR is Accepted.

- 2026-11-07 (#58, ADR-20261107-mail-move): `mail.move` is the second Microsoft write capability (`Mail.ReadWrite`,
  shared with `mail.mark`; no Google scopes). A write capability may also require non-empty configuration
  (`HOOT_MAIL_MOVE_FOLDERS`): flag without it → not enabled (login scopes unchanged), tool absent, one WARNING.

## Related
- Core-components: CC-tool-registry, CC-config, CC-auth
- ADRs: ADR-20261026-auth-token-storage, ADR-20261029-mail-mark
