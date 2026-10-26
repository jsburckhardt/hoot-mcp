Status: done

# Research: untrusted-content sanitiser (#5)

- Binding: CC-sanitiser, ADR-20261026-untrusted-content.
- Threats: forged closing delimiter (guessed or leaked nonce), nested markers, fullwidth/small-form `<` (U+FF1C, U+FE64), fullwidth letters/case tricks, zero-width or bidi chars splitting a delimiter, control chars, oversized input.
- Stdlib suffices: `unicodedata` (NFC for output, per-char NFKC+casefold for look-alike detection), `secrets` for nonces, `re`.
