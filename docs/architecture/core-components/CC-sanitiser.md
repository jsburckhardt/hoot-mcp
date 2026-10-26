# CC-sanitiser: Untrusted content sanitiser

- **Status:** Draft
- **Type:** cross-cutting concern
- **Owns paths:** `src/hoot/content/**`, `tests/content/**`
- **Related ADRs:** ADR-20261026-untrusted-content

## Purpose
Neutralises and marks third-party content before it reaches the agent.

## Touch triggers
New work touches this component if it:
- returns any mail/calendar user-content field
- changes caps, envelope or normalisation

## Rules
- MUST wrap content with per-response nonce delimiters
- MUST strip control/zero-width/bidi chars and cap length with marker
- MUST neutralise delimiter look-alikes inside content
- MUST be pure (no I/O)

## Interfaces
`sanitise(text, limit) -> str`, `wrap(fields, nonce) -> UntrustedEnvelope`.

## Expectations & invariants
- Content cannot terminate or forge an envelope

## Testing
Injection fixtures + property tests; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
