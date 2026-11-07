Status: done

# #58 Opt-in move_messages — Research

## Inputs
- Issue #58 (owner decisions, binding); precedent #40 `mark_read` (ADR-20261029-mail-mark, docs/work/20261029-mark-read).
- Code read: `graph/client.py` (`check_request`, `_WriteGuard`, `_with_retries`, `set_message_read`), `graph/query.py`,
  `graph/validation.py` (`validate_write_id`), `config.py` (`CAPABILITY_SCOPES`, `SCOPE_IMPLIES`,
  `enabled_capabilities`, `capability_scopes`/`required_scopes`), `auth/core.py` (`mail_mark_granted`,
  `_silent_config`, `status`), `google/oauth.py` (`status`), `tools/registry.py` (`select_capabilities`),
  `tools/mail_mark.py`, their tests.

## Graph facts (from Microsoft Graph v1.0 docs, message: move)
- `POST /me/messages/{id}/move`, body `{"destinationId": "<folder id or well-known name>"}`; needs `Mail.ReadWrite`
  (no narrower delegated scope). Response `201 Created` with the moved message, which has a **new id**.
- Folder lookup: `GET /me/mailFolders?$filter=displayName eq '<name>'` lists matching **top-level** folders only
  (children of the root); nested folders need `/childFolders` per parent. OData string literals escape `'` as `''`.
- Throttling: 429 responses are rejected before processing (retry with `Retry-After` is safe); 503 / timeouts are
  ambiguous for a non-idempotent POST.

## Findings
- Scope math already works for two capabilities sharing `Mail.ReadWrite`: `capability_scopes` is a set,
  `SCOPE_IMPLIES` drops `Mail.Read`. Over-scope check: `capability_scopes(enabled)` contains `Mail.ReadWrite` once
  move is enabled. Missing piece: `enabled_capabilities` must add `mail.move`; for Google it must NOT (no Google
  table entry → `capability_scopes` would raise `unknown capability`).
- `auth/core.py` special-cases only `allow_mail_mark` in `_silent_config` (refresh would otherwise request an
  ungranted `Mail.ReadWrite` → `invalid_grant`) and in `status` warnings → generalise to both flags.
- Registry gating had no notion of required configuration → a list precondition is needed for the allowlist,
  with its own single WARNING.
- `Query` has no folder-name filter and rejects raw `$filter` by design → add a typed, validated `display_name`.
- Guard allowed only PATCH; AST tests pin `self._http` verbs to get/patch/aclose → extend to exactly one `post`.
- `json.loads` accepts duplicate keys (last wins) → the guard's "exactly one key" check could be bypassed by a
  body Graph might parse differently; reject duplicates (hardening for both writes).

## Risks
- Hiding mail from the owner (agent moves alerts out of the Inbox) → owner allowlist, approval recommended (T3b).
- Ambiguous failures on a non-idempotent write → no retry except 429 + Retry-After; `error` = outcome unknown.
- Non-ASCII folder names cannot be configured (strict ASCII regex) → documented follow-up.

## Classification
architecture_decision (new write capability) → ADR-20261107-mail-move; CC amendments (tool-registry, config,
graph-client, auth, google-auth).
