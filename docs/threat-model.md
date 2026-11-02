# Threat model — hoot-mcp v0.1.0

Scope: the `hoot` CLI and stdio MCP server (read-only mail and calendar for a personal Microsoft
account). Components, trust boundaries and flows are drawn in
[architecture/overview.md](architecture/overview.md); decisions are in the
[ADRs](architecture/adrs/README.md).

## Assets

| Asset | Where it lives | Why it matters |
|---|---|---|
| Refresh and access tokens (MSAL cache) | OS keyring entries `hoot-mcp` / client ID (legacy) and `«client_id»:«account»` (named accounts; non-secret name index `«client_id»/index`); process memory while running | Grants mailbox/calendar access for up to the refresh-token lifetime |
| Mailbox and calendar content | Microsoft Graph; transiently in process memory and in the agent's context | Private correspondence, contacts, schedule |
| Granted consent (scopes) | Microsoft account | Defines the maximum damage a stolen token can do |
| Integrity of agent actions | MCP client / LLM | Injected content could steer the agent's other tools |

## Actors

| Actor | Capability |
|---|---|
| Malicious email or calendar-invite author | Fully controls subject, sender name, body, location, join URL of items that land in the mailbox |
| Compromised dependency (PyPI / supply chain) | Code execution inside the hoot process |
| Local malware running as the same OS user | Can read process memory, call the keyring, modify the `hoot` install and MCP client config |
| Curious or misaligned agent / LLM | Chooses tool calls and arguments; reads all output |
| Other MCP servers in the same client | Share the agent's context; may exfiltrate what hoot returns |
| Network attacker | Can observe/alter traffic only if TLS is broken |

## Trust boundaries

See the component diagram in [overview.md](architecture/overview.md#component-view-and-trust-boundaries).
Untrusted inputs to hoot: **everything Graph returns** and **every tool argument from the agent**.
Trusted: the local user, the OS keyring, environment configuration, Microsoft identity platform (TLS).

## Threats, mitigations, residual risk

| # | Threat | Mitigations | Residual risk |
|---|---|---|---|
| T1 | **Prompt injection via content** — an email/invite tells the agent to forward mail, call tools or leak data | All user-content fields sanitised (control/invisible/bidi stripped, NFC, length caps) and wrapped in envelopes with a per-response CSPRNG nonce the content cannot know; look-alike delimiters neutralised; fixed trust notice; plain-text bodies only; no write tools by default, and the only opt-in write is `mark_read` (T3a) ([ADR untrusted-content](architecture/adrs/ADR-20261026-untrusted-content.md), [CC-sanitiser](architecture/core-components/CC-sanitiser.md)) | **High (inherent).** Marking cannot stop an LLM from following injected instructions. Read-only data can still be exfiltrated through the agent's other tools (web fetch, send, shell, other MCP servers). Use least-tool agents: pair hoot only with tools that cannot send data out, or require user confirmation for them; keep agent prompts strict |
| T2 | **Token theft from keyring or memory** | Tokens only in an exact backend allow-list — `keyring.backends.SecretService.Keyring`, `keyring.backends.libsecret.Keyring`, `keyring.backends.macOS.Keyring` (`ALLOWED_BACKENDS` in `src/hoot/auth/store.py`); all other backends, including subclasses, plaintext/file/null, Windows and third-party, are refused (fail closed); never logged or printed; keyring calls time-boxed ([ADR auth-token-storage](architecture/adrs/ADR-20261026-auth-token-storage.md)) | Same-user malware can read an unlocked keyring or process memory. A headless setup whose keyring is unlocked at boot and never locked is effectively always readable by same-user processes. Out of reach for hoot; lock the keyring when idle and revoke consent if suspected |
| T2a | **Wrong or mixed accounts** (#38) — an agent reads the wrong mailbox, or a sign-in lands in the wrong named account | One server per account bound by `HOOT_ACCOUNT`, no `account` tool argument and no fallback to other entries, so injected content cannot switch mailboxes; account names are strictly validated (no `:`, `/`, `..`) so no name aliases another entry; `hoot login --account NAME --expect ADDRESS` stores nothing unless the signed-in address matches ([ADR multi-account](architecture/adrs/ADR-20261028-multi-account.md)) | All account entries belong to the same OS user: any same-user process (including another hoot instance) can read every account's tokens — named accounts are not an isolation boundary. Without `--expect`, signing in with the wrong Microsoft account in the browser stores it under the chosen name (check `hoot status`). Signed-in addresses (personal data) are printed by `hoot status` and `hoot login` on the user's own terminal; they are never written to server logs (`hoot serve` logs only the account *name* at INFO) or tool errors |
| T3a | **Mail modification via the opt-in mark capability** (#40) — `Mail.ReadWrite` lets the token move, edit or delete mail | Off by default; opt-in per account (`HOOT_ALLOW_MAIL_MARK` in that server's env **and** re-consent with `hoot login --account NAME`); `mark_read` registered only with flag + granted scope; the only non-GET request hoot can build is `PATCH /me/messages/{id}` with body exactly `{"isRead": bool}` (dedicated typed client method, no generic write) — enforced by a write guard in the HTTP transport that rejects any other non-GET request, path, query or body field before sending (runtime/AST tests are smoke checks); ≤50 strictly validated ids (no `/`) per call, one 60 s deadline per call; returns no content; INFO log of the changed count only (no ids); undo with `read=false` ([ADR mail-mark](architecture/adrs/ADR-20261029-mail-mark.md)) | The **token** can delete/move mail (not send): a compromised dependency or same-user malware holding it could. An injected agent can flip read state of up to 50 messages per call and, by paging, of the **whole mailbox** (hiding new mail from the user); hoot keeps **no record of the previous state**, so a mass change cannot be reverted precisely. **Require client approval for `mark_read`** (do not auto-approve); enable only for accounts that need it; revoke consent when no longer needed. A result of `error` means unknown, not unchanged |
| T3 | **Over-scoped consent** — token holds more rights than needed | Login requests exactly enabled-capability scopes; write tools only exist with flag **and** consent; granted ⊃ enabled → `hoot status` warns and writes are disabled; consent-revocation URL shown on logout ([ADR scope-capability-model](architecture/adrs/ADR-20261026-scope-capability-model.md)) | Old consent persists at Microsoft until the user revokes it |
| T4 | **Log leakage** of tokens, URLs, search terms or content | Logs to stderr only, default `WARNING`; redaction filter; HTTP library loggers silenced even if a dependency reconfigures logging; errors are fixed codes, never response bodies or exception text ([ADR errors-logging](architecture/adrs/ADR-20261026-errors-logging.md), [CC-logging](architecture/core-components/CC-logging.md)) | Tool error messages and the WARNING log line include the Graph `request-id` (or `client-request-id`) response header so failures can be correlated with Microsoft; it identifies the request, not the user or content (`src/hoot/graph/errors.py`, `src/hoot/graph/client.py`). MCP clients may log tool **outputs** themselves |
| T5 | **SSRF / token leak via `@odata.nextLink`** pointing elsewhere | Only `https://graph.microsoft.com/v1.0` is called; nextLink followed only if scheme `https`, same host and `/v1.0/` prefix; page cap ([CC-graph-client](architecture/core-components/CC-graph-client.md)) | Low |
| T6 | **Input injection into OData / URL paths** from agent arguments | Queries built only from typed fields (no raw `$filter`/`$search`); resource IDs validated (charset, length) and URL-encoded; `"` and control characters rejected in search terms; pydantic models with bounds for every input | Low; Graph's own search semantics still apply |
| T7 | **Supply chain** — malicious or vulnerable dependency | Few, official dependencies; everything pinned in `uv.lock`; release publishes hash-pinned `requirements.lock`; release built only from commits on `main`, checksum-cross-checked before PyPI (tag signing advisory on the current plan); PyPI trusted publishing; CI in devcontainer with least privilege ([ADR supply-chain-pinning](architecture/adrs/ADR-20261026-supply-chain-pinning.md), [ADR release-telemetry](architecture/adrs/ADR-20261026-release-telemetry.md)) | A compromised pinned version still executes with full access; installing without hash-enforced locked dependencies widens the window |
| T8 | **Telemetry** silently exporting data | No telemetry; OpenTelemetry API is a no-op without an SDK; `tests/test_no_telemetry.py` asserts no OTel SDK, exporter entry point or extra OTel distribution is installed and that `OTEL_*` env vars enable nothing ([ADR release-telemetry](architecture/adrs/ADR-20261026-release-telemetry.md)) | A user-installed OTel SDK in the same environment could change this; use `uv tool install` isolation |
| T9 | **DoS via huge bodies or pathological text** | Body/field length caps; sanitiser uses only simple regexes without nested quantifiers (worst-case bracket runs timed in `test_wrap_is_linear_on_bracket_runs`, `tests/content/test_sanitiser.py`); mail `limit` ≤ 50, events/folders ≤ 100, date ranges ≤ 366 days; `search_events` scans at most `SEARCH_SCAN_LIMIT` (100) occurrences (`src/hoot/tools/calendar.py`, tested in `tests/tools/test_calendar.py`); HTTP timeouts and bounded retries honouring `Retry-After` | Graph throttling can still make tools temporarily unavailable |
| T10 | **Malicious agent tool arguments** (e.g. enumerate everything, odd IDs, cursors) | Strict pydantic validation; opaque, versioned, validated cursors; read-only scopes by default; the only (opt-in) write is `mark_read`; tool set fixed at startup | An agent can read anything the scopes allow — that is the product. Only connect hoot to agents you trust with your mailbox |
| T11 | **Device-code phishing** — attacker gets the user to approve a code for the attacker's session | Only the user runs `hoot login` locally; codes shown only on the user's terminal; app is the user's own registration | Users approving codes they did not request; Microsoft's consent screen is the last check |
| T12 | **Google OAuth callback hijack** (#42, proposed) — a local process or a forged/pasted URL injects an authorization code, or steals ours | PKCE `S256` (the code is useless without our verifier); 256-bit `state` compared in constant time; listener on `127.0.0.1` ephemeral port only, `Host` checked, GET `/` only, fixed page, single use, 300 s timeout; paste accepted only for our exact `redirect_uri`; pasted URL read without echo; no OOB ([ADR google-oauth](architecture/adrs/ADR-20261102-google-oauth.md)) | Same-user malware can already read the keyring (T2). A user who pastes a URL from someone else's sign-in gets nothing (state mismatch) |
| T13 | **Over-powered Google token** — `gmail.modify` also allows compose/**send** and trash; Gmail scopes are restricted | Read-only default requests `gmail.readonly` + `calendar.events.readonly`; `gmail.modify` only with `HOOT_ALLOW_MAIL_MARK` + re-consent; Google transport guard allows only `POST …/messages/{hex id}/modify` with body exactly `{removeLabelIds:[UNREAD]}`/`{addLabelIds:[UNREAD]}`; no other non-GET constructible ([ADR google-provider](architecture/adrs/ADR-20261102-google-provider.md)) | A compromised dependency holding a `gmail.modify` token could **send mail as the user** (worse than Microsoft `Mail.ReadWrite`). Enable mark only where needed; revoke at https://myaccount.google.com/permissions |
| T14 | **Google client secret disclosure** | Desktop-app secrets are not confidential by Google's design (public client + PKCE); still never logged/printed/in `repr`, redacted, only in the MCP client env | Someone with the id+secret can impersonate the app's consent screen to *other* users, not access the owner's data without the owner's consent and tokens |
| T15 | **Unverified Google app / token expiry** — Testing apps lose refresh tokens after 7 days; unverified production apps show a warning | Documented owner choice (README, plan D1); expired grant → fixed `auth_required` with a re-login hint, never a crash | Availability only; users may become habituated to clicking through the unverified-app screen — only for their **own** client id |

## Out of scope

- Compromise of the OS user account, root, or the OS keyring itself.
- Compromise of Microsoft identity / Graph or of TLS.
- Behaviour of the MCP client, the LLM, and other MCP servers (including what they log or send).
- Windows (unsupported in v0.1.0).
- Multi-user or remote (HTTP) deployment — hoot is stdio-only, one OS user; each server process serves exactly one account.
- Work/school (Entra ID) accounts — the authority is `consumers` only.

## Assumptions

- The user registered their own public-client app with *Personal Microsoft accounts only* and no secret.
- The keyring is unlocked only while the user's session is active.
- hoot is installed from a locked clone (`uv sync --locked`), a reviewed full commit SHA, or (from v0.1.0) a release installed with hash-enforced dependencies (docs/release.md).
- The MCP client launches hoot locally over stdio and passes only the documented environment variables.
- The agent's system prompt tells it to treat `<<untrusted:…>>` content as data.
