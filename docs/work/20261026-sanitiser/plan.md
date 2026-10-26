Status: done

# Plan

1. `src/hoot/content/sanitiser.py`: `new_nonce`, `sanitise`, `wrap`, `BODY_LIMIT`, `FIELD_LIMIT`, `TRUST_NOTICE`; re-export from `hoot.content`.
2. `sanitise`: line separators (CR, CRLF, U+2028/2029, NEL) -> `\n`; NFC; drop Cc/Cf/Cs except `\n`/`\t` plus explicit zero-width/bidi/BOM set; cap with `…[truncated N chars]`.
3. `wrap`: fold content per char (NFKC + casefold, invisibles dropped) keeping an index map; find `<\s*<\s*/?\s*untrusted`; replace the original `<`-chars of each hit with a single `«`; repeat until stable; add envelope.
4. Tests in `tests/content/`: fixtures + seeded random property test (3000 cases).
