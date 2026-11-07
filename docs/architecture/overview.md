# Architecture overview

Diagrams are Mermaid (rendered by GitHub; no tooling). Names match the code; each box
names its owning core-component (CC). Decisions behind them live in [ADRs](adrs/README.md).

## Component view and trust boundaries

```mermaid
flowchart LR
    subgraph Host["Host machine (runs as the user)"]
        Agent["MCP client<br/>(Hermes)"]
        subgraph Hoot["hoot process — stdio only, no network listener"]
            CLI["cli.py<br/>hoot login|logout|status|serve<br/>CC-cli"]
            Cfg["config.py<br/>env → Config, capabilities → scopes<br/>CC-config"]
            Log["logging.py<br/>stderr + RedactionFilter<br/>CC-logging"]
            Srv["server.py<br/>build_server / run_stdio<br/>CC-tool-registry"]
            Reg["tools/registry.py<br/>CAPABILITIES, select_capabilities<br/>CC-tool-registry"]
            Tools["tools/mail.py, tools/calendar.py<br/>ToolSpec handlers<br/>tools/mail_mark.py, mail_move.py (opt-in writes)<br/>tools/_meta.py (metadata checks)"]
            Deps["tools/deps.py<br/>ToolDeps / make_deps"]
            San["content/sanitiser.py<br/>sanitise → wrap → Envelope<br/>CC-sanitiser"]
            Auth["auth/core.py<br/>MSAL device code, silent token<br/>CC-auth"]
            Store["auth/store.py<br/>keyring allowlist, timeout, busy lock<br/>CC-auth"]
            GC["graph/client.py, query.py, validation.py<br/>GraphClient, typed Query<br/>CC-graph-client"]
            GTools["tools/gmail.py, gmail_mark.py, gcal.py<br/>Google handlers (same tool names)<br/>CC-tool-registry"]
            GOA["google/oauth.py, loopback.py<br/>loopback + PKCE, refresh, revoke<br/>CC-google-auth"]
            GGC["google/client.py, validation.py<br/>GoogleClient + _GoogleWriteGuard<br/>CC-google-client"]
            LB["127.0.0.1:random port<br/>(only during hoot login)"]
        end
        KR[("OS keyring<br/>Secret Service / macOS Keychain")]
    end
    subgraph MS["Microsoft cloud"]
        Login["login.microsoftonline.com/consumers"]
        Graph["graph.microsoft.com/v1.0"]
    end
    subgraph G["Google cloud"]
        GAcc["accounts.google.com<br/>(user's browser only)"]
        GTok["oauth2.googleapis.com<br/>token / revoke"]
        GApi["gmail.googleapis.com/gmail/v1/users/me<br/>www.googleapis.com/calendar/v3/calendars/{configured id}/events"]
    end

    Agent <-- "JSON-RPC over stdin/stdout" --> Srv
    CLI --> Cfg & Log
    CLI -- serve --> Srv
    CLI -- login/logout/status --> Auth
    Srv --> Reg
    Reg -- "HOOT_PROVIDER=microsoft" --> Tools
    Reg -- "HOOT_PROVIDER=google" --> GTools
    Srv -- "make_deps (one client per provider)" --> Deps
    Deps --> GC & GGC
    Tools --> GC
    Tools --> San
    GTools --> GGC
    GTools --> San
    GC -- "token_provider" --> Auth
    GGC -- "token_provider" --> Auth
    Auth -- "provider=google" --> GOA
    Auth --> Store --> KR
    GOA --> Store
    Auth -- "HTTPS (MSAL)" --> Login
    GC -- "HTTPS (httpx2)" --> Graph
    GOA -- "HTTPS (httpx2): token, revoke, profile" --> GTok
    GOA --- LB
    GAcc -. "browser redirect" .-> LB
    GGC -- "HTTPS (httpx2), guarded" --> GApi

    classDef untrusted fill:#fde2e2,stroke:#c00;
    classDef secret fill:#fff3cd,stroke:#b8860b;
    class Graph,GApi untrusted;
    class KR,Store secret;
```

Trust notes:
- **Untrusted input:** everything returned by Graph or Gmail/Calendar (mail/calendar content) and every tool argument from the agent.
  Content reaches the agent only inside an `Envelope` (per-response nonce); metadata is re-validated (`_meta.py`).
- **Secrets:** the MSAL token cache and the Google token entry exist only in the OS keyring (allowlisted backends). Tokens never reach
  stdout, logs or errors.
- **Google login listener:** `127.0.0.1` only, random port, open only while `hoot login` waits (≤5 min); state +
  PKCE bind the redirect to that attempt. The server never starts a sign-in.
- **stdout** carries MCP protocol frames only; all logs go to stderr through `RedactionFilter`.

## `hoot login` (device code)

```mermaid
sequenceDiagram
    actor User
    participant CLI as cli._cmd_login
    participant Auth as auth.login
    participant Store as auth.store
    participant MSAL as MSAL PublicClientApplication
    participant AAD as login.microsoftonline.com/consumers

    User->>CLI: hoot login
    CLI->>Auth: login(config, prompt=stderr)
    Auth->>Auth: request_scopes(config) → Mail.Read Calendars.Read<br/>(HOOT_ALLOW_MAIL_MARK or MAIL_MOVE + folders: Mail.ReadWrite instead of Mail.Read)
    Auth->>Store: ensure_secure(timeout) (allowlist + reachable)
    Auth->>MSAL: initiate_device_flow(scopes) (fresh empty cache)
    MSAL->>AAD: device code request
    AAD-->>MSAL: user_code + verification URI
    Auth-->>User: "Go to microsoft.com/link, enter CODE" (stderr)
    User->>AAD: signs in with personal account, consents
    MSAL->>AAD: poll token endpoint
    AAD-->>MSAL: access + refresh token (scope)
    Auth->>Store: save(client_id, cache) (timeout, busy lock)
    Store->>Store: keyring service "hoot-mcp"
    Auth-->>CLI: username
    CLI-->>User: "Signed in as …" (stderr)
```

## `hoot login --provider google` (loopback + PKCE, ADR-20261102-google-oauth)

```mermaid
sequenceDiagram
    actor User
    participant CLI as cli._cmd_login
    participant OA as google.oauth.login
    participant LB as google.loopback.Listener (127.0.0.1, port 0)
    participant Browser as Browser (any device)
    participant Tok as oauth2.googleapis.com
    participant Gm as gmail.googleapis.com (profile)
    participant Store as auth.store

    User->>CLI: hoot login --provider google --account NAME --expect ADDR
    CLI->>OA: login(config, prompt, read_paste, expect)
    OA->>OA: pkce_pair (S256), state (secrets), request_scopes
    OA->>LB: bind 127.0.0.1:0
    OA-->>User: auth URL (stderr) + hidden paste prompt
    User->>Browser: open URL, approve (unverified-app warning once)
    alt same machine or ssh -L
        Browser->>LB: GET /?state=…&code=…
    else headless
        User->>OA: paste the 127.0.0.1 URL from the address bar
    end
    OA->>OA: first valid result wins, state compared in constant time
    OA->>Tok: POST token (code, verifier, client id/secret)
    Tok-->>OA: access + refresh token, granted scope
    OA->>Gm: GET users/me/profile
    alt --expect mismatch
        OA->>Tok: POST revoke (best-effort), store nothing
    else ok
        OA->>Store: save google:client_id:account (keyring)
    end
    OA-->>CLI: address
```

## `hoot serve` startup and capability gating

```mermaid
sequenceDiagram
    participant Agent as MCP client (Hermes)
    participant CLI as cli._cmd_serve
    participant Auth as auth.granted_scopes
    participant Srv as server.run_stdio / build_server
    participant Reg as registry.select_capabilities

    Agent->>CLI: spawn `hoot serve` (env: HOOT_CLIENT_ID, …, DBUS_SESSION_BUS_ADDRESS)
    CLI->>Auth: granted_scopes(config)
    alt signed in
        Auth-->>CLI: scopes from newest cache entry (never decoded)
    else not signed in / keyring unavailable
        Auth-->>CLI: AuthError → frozenset()
    end
    CLI->>Srv: run_stdio(config, scopes, make_deps(config))
    Srv->>Srv: setup_logging (stderr, redaction)
    Srv->>Reg: select_capabilities(config, scopes)
    Note over Reg: READ caps → always<br/>WRITE caps → flag AND (mail.move: HOOT_MAIL_MOVE_FOLDERS non-empty)<br/>AND scope granted AND not over-scoped<br/>(scopes per HOOT_PROVIDER: mail.mark = Mail.ReadWrite or gmail.modify,<br/>mail.move = Mail.ReadWrite or gmail.modify, calendar.write inert)
    Reg-->>Srv: capabilities
    Note over Srv: factories_for(config.provider): microsoft → mail/calendar/mail_mark/mail_move,<br/>google → gmail/gcal/gmail_mark/gmail_move, ToolDeps holds only that provider's client
    loop each ToolSpec
        Srv->>Srv: _check_spec (kind, Envelope for content, extra=forbid, write annotations) → add_tool
    end
    Srv->>Srv: lock add_tool / remove_tool
    Agent->>Srv: initialize, tools/list
    Srv-->>Agent: fixed tool set (7 read tools, plus mark_read / move_messages when opted in)
```

## Tool call: `get_message`

```mermaid
sequenceDiagram
    participant Agent as MCP client
    participant Tool as tools.mail get_message (_guard)
    participant GC as GraphClient
    participant Auth as auth.get_access_token
    participant Store as auth.store / keyring
    participant Graph as graph.microsoft.com
    participant San as content.sanitiser

    Agent->>Tool: tools/call get_message {id}
    Tool->>Tool: validate input (extra=forbid, validate_id)
    Tool->>GC: get(/me/messages/{id}, Query(select), body_text=True)
    loop each attempt (≤3 retries on 429/503, overall deadline)
        GC->>Auth: token_provider()
        Auth->>Auth: per-loop asyncio.Lock
        Auth->>Store: load cache (timeout)
        Auth->>Auth: acquire_token_silent (thread, refresh if expired)
        opt cache changed
            Auth->>Store: save cache
        end
        Auth-->>GC: access token
        GC->>Graph: GET (Bearer, Prefer timezone + body text)
    end
    Graph-->>GC: JSON message (untrusted)
    GC-->>Tool: dict (errors → fixed GraphError codes)
    Tool->>Tool: metadata via _meta (id, dates)
    Tool->>San: envelope({subject, from, to, cc, body}, limits, new_nonce())
    San-->>Tool: Envelope{untrusted: true, notice, fields wrapped in nonce tags}
    Tool-->>Agent: structured result (metadata + content Envelope)
    Note over Tool,Agent: Any failure → fixed message (e.g. "Not signed in: run `hoot login`"),<br/>never Graph bodies or exception text
```

## Calendar search (no Graph `$search` for events)

```mermaid
flowchart TD
    A[search_events query, start, end] --> B{range valid?<br/>tz-aware, DST gap rejected, ≤366 days}
    B -- no --> X[invalid_input]
    B -- yes --> C[GraphClient.paginate_page /me/calendarView<br/>≤100 items, ≤5 pages]
    C --> D[sort by start client-side]
    D --> E[match NFC + casefold on subject, location, bodyPreview]
    E --> F[Envelope for matches<br/>scanned, scan_capped, scanned_until]
```

## Tool call: `mark_read` (opt-in, ADR-20261029-mail-mark)

```mermaid
sequenceDiagram
    participant Agent as MCP client
    participant Tool as tools.mail_mark mark_read
    participant GC as GraphClient.set_message_read
    participant Graph as graph.microsoft.com

    Agent->>Tool: tools/call mark_read {ids (1..50), read}
    Tool->>Tool: validate_id every id + uniqueness (before any request)
    loop each id, sequential
        GC->>Graph: PATCH /me/messages/{id} body {"isRead": read}
        Graph-->>GC: 200 (body discarded) / 404 / error
        GC-->>Tool: ok / GraphError(code)
    end
    Tool-->>Agent: {results: [{id, status, error_code?}], updated} (no content)
```

## Tool call: `move_messages` (opt-in, Microsoft, ADR-20261107-mail-move)

```mermaid
sequenceDiagram
    participant Agent as MCP client
    participant Tool as tools.mail_move move_messages
    participant GC as GraphClient (write guard)
    participant Graph as graph.microsoft.com

    Agent->>Tool: tools/call move_messages {ids (1..50), folder}
    Tool->>Tool: folder in HOOT_MAIL_MOVE_FOLDERS (casefold), ids strict + unique (before any request)
    Tool->>GC: get /me/mailFolders, Query(display_name=configured name, top=2)
    GC->>Graph: GET /me/mailFolders?$filter=displayName eq 'name'
    Graph-->>GC: value
    GC-->>Tool: exactly one top-level match with a valid id, else ToolError (never created)
    loop each id, sequential (60 s budget)
        Tool->>GC: move_message(id, folder_id)
        GC->>Graph: POST /me/messages/{id}/move body {"destinationId": folder_id}
        Graph-->>GC: 201 {id: new id, ...} / 404 / error (retry only 429 + Retry-After)
        GC-->>Tool: validated new id / GraphError(code)
    end
    Tool-->>Agent: {results: [{id, status, error_code?, new_id?}], moved} (no content)
```
