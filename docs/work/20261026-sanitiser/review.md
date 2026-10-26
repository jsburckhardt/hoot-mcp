Status: done

# Review

Hardening applied per review (commit `fix(content): harden sanitiser per review`):
- `SanitisedStr` NewType; `wrap(text: SanitisedStr, nonce)` validates nonce `^[0-9a-f]{16}$`.
- Default_Ignorable, Cc (except `\n`/`\t`), Cf, Cs and U+2800 stripped.
- Look-alike fold (NFKD, drop M*/Cf/Cc/ignorables, confusables, casefold); `<`-class chars before `untrusted` → `[`; bounded loop.
- Truncation cap includes marker; safe-boundary cut; mid-fake-marker cut tested.
- Independent test oracle (L/N/P/S/Z filter, separate confusables table), 5000 seeded iterations.
- `envelope()` added; CC-sanitiser and ADR amended (nonce = primary control).
- Verified: format, lint, mypy, 103 tests, build green in devcontainer; `git diff --check` on host.

| R2 | Quadratic regex scan on long `<` runs | Lookbehind `(?<!<)<+…` makes scan linear; regression test on 20k-char runs |
