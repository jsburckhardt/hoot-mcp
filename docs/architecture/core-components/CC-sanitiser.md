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
- MUST wrap content with per-response nonce delimiters. The nonce is the PRIMARY control: 16 lowercase hex chars from a CSPRNG (`new_nonce()`), fresh per response; `wrap` rejects anything not matching `^[0-9a-f]{16}$` with `ValueError`.
- MUST `sanitise` before `wrap`: `sanitise` returns `SanitisedStr` (a `NewType`) and `wrap` only accepts `SanitisedStr`, enforced by mypy.
- `sanitise` MUST normalise line breaks to `\n`, NFC-normalise, and strip Cc (except `\n`, `\t`), Cf, Cs, every Unicode Default_Ignorable code point (hard-coded list; stdlib has no property API) and U+2800.
- MUST cap length; the cap INCLUDES the `…[truncated N chars]` marker. The cut backs off so it never lands before a combining mark, ZWJ or variation selector. If the limit is smaller than the marker, text is hard-cut with no marker.
- MUST neutralise delimiter look-alikes inside content (defence-in-depth). Look-alike fold, per char: NFKD → drop categories M*, Cf, Cc and default-ignorables → confusables map (U+2039, U+3008, U+2329, U+276E, U+02C2, U+1438, U+FF1C, U+FE64, U+00AB → `<`; U+2215, U+2044, U+29F8, U+FF0F → `/`) → casefold. Where one or more `<`-class chars, optionally followed by whitespace or `/`, precede `untrusted`, those `<`-class chars are replaced with `[` (chosen because `[` never folds to `<`, so replacement cannot create a new match and the loop terminates).
- MUST be pure (no I/O)

## Interfaces
- `new_nonce() -> str`
- `sanitise(text: str | None, limit: int) -> SanitisedStr`
- `wrap(text: SanitisedStr, nonce: str) -> str`
- `envelope(fields: Mapping[str, str | None], limits: Mapping[str, int], nonce: str) -> Envelope` → `Envelope(untrusted=True, notice=TRUST_NOTICE, fields={name: wrapped})`; `Envelope` is a frozen pydantic model (`untrusted: Literal[True]`, `notice: str`, `fields: dict[str, str]`, `extra="forbid"`) that tool output models embed as a field (limit per field from `limits`, default `FIELD_LIMIT`).

## Expectations & invariants
- Content cannot terminate or forge an envelope
- Accepted false positives: harmless text matching the fold, e.g. `«untrusted users»`, is neutralised too (`[untrusted users»`). This is accepted; the cost is cosmetic.

## Testing
Injection fixtures + property tests; `just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
