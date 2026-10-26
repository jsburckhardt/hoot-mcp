Status: done

# Implementation

- Added `src/hoot/content/{__init__,sanitiser}.py`, `tests/content/{__init__,test_sanitiser}.py`.
- `just verify` steps all green in the devcontainer (24 tests); `git diff --check` run on host because the worktree `.git` file points at a host path not mounted in the container.
- Deviation: CC-sanitiser lists `wrap(fields, nonce) -> UntrustedEnvelope`; issue #5 specifies `wrap(text, nonce) -> str`. Implemented per issue; the structured envelope (`untrusted: true` + `TRUST_NOTICE`) belongs to the tool-output layer. CC doc should be aligned by its owner.
- `wrap` does not itself sanitise; callers use `wrap(sanitise(x, limit), nonce)`. `wrap` still detects delimiters split by invisible chars.
