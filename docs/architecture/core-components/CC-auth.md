# CC-auth: Authentication and token storage

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/auth/**`, `tests/auth/**`
- **Related ADRs:** ADR-20261026-auth-token-storage, ADR-20261026-scope-capability-model

## Purpose
Obtains and refreshes Graph access tokens for a personal account without plaintext persistence.

## Touch triggers
New work touches this component if it:
- touches MSAL, scopes, token cache or keyring
- changes login/logout/status behaviour

## Rules
- MUST use authority `consumers` and device code flow for login
- MUST store the cache only in a secure keyring backend; fail closed otherwise
- MUST NOT log, print or return token material
- MUST request exactly the scopes of enabled capabilities
- MUST NOT start interactive flows from the server
- MUST run MSAL calls via `asyncio.to_thread` under one lock
- MUST read granted scopes from MSAL results, never decode tokens
- MUST time out keyring access (`auth_required` on failure)
- MUST keep `enable_pii_log=False`

## Interfaces
`login(config, prompt)`, `logout(config)`, `status(config) -> AuthStatus`, `get_access_token(config) -> str`, `granted_scopes(config) -> frozenset[str]`.

## Expectations & invariants
- No token bytes ever reach stdout/stderr
- Insecure keyring backend → error

## Testing
Fake MSAL app + in-memory secure keyring backend; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
