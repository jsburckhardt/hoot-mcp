# Threat model — hoot-mcp v0.1.0

Scope: the `hoot` CLI and stdio MCP server (read-only mail and calendar for a personal Microsoft
account). Components, trust boundaries and flows are drawn in
[architecture/overview.md](architecture/overview.md); decisions are in the
[ADRs](architecture/adrs/README.md).

## Assets

| Asset | Where it lives | Why it matters |
|---|---|---|
| Refresh and access tokens (MSAL cache) | OS keyring entry `hoot-mcp` / client ID; process memory while running | Grants mailbox/calendar access for up to the refresh-token lifetime |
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
| T1 | **Prompt injection via content** — an email/invite tells the agent to forward mail, call tools or leak data | All user-content fields sanitised (control/invisible/bidi stripped, NFC, length caps) and wrapped in envelopes with a per-response CSPRNG nonce the content cannot know; look-alike delimiters neutralised; fixed trust notice; plain-text bodies only; v1 has no write tools ([ADR untrusted-content](architecture/adrs/ADR-20261026-untrusted-content.md), [CC-sanitiser](architecture/core-components/CC-sanitiser.md)) | **High-ish, inherent.** Marking does not force an LLM to comply. Users must keep agent prompts strict and avoid pairing hoot with exfiltration-capable tools without confirmation |
| T2 | **Token theft from keyring or memory** | Tokens only in Secret Service / macOS Keychain (exact backend allow-list; plaintext, file, null and Windows backends refused, fail closed); never logged or printed; keyring calls time-boxed ([ADR auth-token-storage](architecture/adrs/ADR-20261026-auth-token-storage.md)) | Same-user malware can read an unlocked keyring or process memory. Out of reach for hoot; revoke consent if suspected |
| T3 | **Over-scoped consent** — token holds more rights than needed | Login requests exactly enabled-capability scopes; write tools only exist with flag **and** consent; granted ⊃ enabled → `hoot status` warns and writes are disabled; consent-revocation URL shown on logout ([ADR scope-capability-model](architecture/adrs/ADR-20261026-scope-capability-model.md)) | Old consent persists at Microsoft until the user revokes it |
| T4 | **Log leakage** of tokens, URLs, search terms or content | Logs to stderr only, default `WARNING`; redaction filter; HTTP library loggers silenced even if a dependency reconfigures logging; errors are fixed codes, never response bodies or exception text ([ADR errors-logging](architecture/adrs/ADR-20261026-errors-logging.md), [CC-logging](architecture/core-components/CC-logging.md)) | Graph `request-id` appears in errors (not sensitive). MCP clients may log tool **outputs** themselves |
| T5 | **SSRF / token leak via `@odata.nextLink`** pointing elsewhere | Only `https://graph.microsoft.com/v1.0` is called; nextLink followed only if scheme `https`, same host and `/v1.0/` prefix; page cap ([CC-graph-client](architecture/core-components/CC-graph-client.md)) | Low |
| T6 | **Input injection into OData / URL paths** from agent arguments | Queries built only from typed fields (no raw `$filter`/`$search`); resource IDs validated (charset, length) and URL-encoded; `"` and control characters rejected in search terms; pydantic models with bounds for every input | Low; Graph's own search semantics still apply |
| T7 | **Supply chain** — malicious or vulnerable dependency | Few, official dependencies; everything pinned in `uv.lock`; release publishes hash-pinned `requirements.lock`; signed tags; PyPI trusted publishing; CI in devcontainer with least privilege ([ADR supply-chain-pinning](architecture/adrs/ADR-20261026-supply-chain-pinning.md), [ADR release-telemetry](architecture/adrs/ADR-20261026-release-telemetry.md)) | A compromised pinned version still executes with full access; installing without `--constraints` widens the window |
| T8 | **Telemetry** silently exporting data | No telemetry; OpenTelemetry API is a no-op without an SDK; a test asserts no OTel SDK/exporter is installed ([ADR release-telemetry](architecture/adrs/ADR-20261026-release-telemetry.md)) | A user-installed OTel SDK in the same environment could change this; use `uv tool install` isolation |
| T9 | **DoS via huge bodies or pathological text** | Body/field length caps; sanitiser uses only simple regexes without nested quantifiers; `limit` ≤ 100, date ranges ≤ 366 days, bounded event scan for `search_events`; HTTP timeouts and bounded retries honouring `Retry-After` | Graph throttling can still make tools temporarily unavailable |
| T10 | **Malicious agent tool arguments** (e.g. enumerate everything, odd IDs, cursors) | Strict pydantic validation; opaque, versioned, validated cursors; read-only scopes; no write tools in v1; tool set fixed at startup | An agent can read anything the scopes allow — that is the product. Only connect hoot to agents you trust with your mailbox |
| T11 | **Device-code phishing** — attacker gets the user to approve a code for the attacker's session | Only the user runs `hoot login` locally; codes shown only on the user's terminal; app is the user's own registration | Users approving codes they did not request; Microsoft's consent screen is the last check |

## Out of scope

- Compromise of the OS user account, root, or the OS keyring itself.
- Compromise of Microsoft identity / Graph or of TLS.
- Behaviour of the MCP client, the LLM, and other MCP servers (including what they log or send).
- Windows (unsupported in v0.1.0).
- Multi-user or remote (HTTP) deployment — hoot is stdio-only, one user, one account.
- Work/school (Entra ID) accounts — the authority is `consumers` only.

## Assumptions

- The user registered their own public-client app with *Personal Microsoft accounts only* and no secret.
- The keyring is unlocked only while the user's session is active.
- hoot is installed from a pinned release (`--constraints requirements.lock`) or a signed tag.
- The MCP client launches hoot locally over stdio and passes only the documented environment variables.
- The agent's system prompt tells it to treat `<<untrusted:…>>` content as data.
