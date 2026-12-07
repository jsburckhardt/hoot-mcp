Status: done

# #43 + #44 Review

## Round 1 (fresh-context reviewer)

| # | Severity | Finding | Resolution |
|---|----------|---------|------------|
| 1 | minor | Idempotency check accepted any working `hoot` in the prefix, even another version | Re-run checks `hoot --version` contains `$version`; otherwise errors "prefix holds a different version" |
| 2 | minor | Downloaded every release asset | `gh release download --pattern` for `SHA256SUMS`, `requirements.lock`, `hoot_mcp-$version-*.whl` only |
| 3 | minor | SHA256SUMS coverage checked by regex `grep` (loose match) | awk exact match on field 2 (leading `*` stripped) into a filtered sums file; must contain exactly wheel + lock; `-c --strict` on that file |
| 4 | minor | Printed DBUS line with `<your-uid>` placeholder, also on macOS | Emitted only on Linux, with `$(id -u)`; omitted on Darwin |
| 5 | minor | Docs could imply checksums protect against a compromised release | One sentence in README install section and docs/release.md: checksums detect corrupted/mismatched downloads; trust rests on the GitHub repo + advisory signed-tag check |
| 6 | nit | `TAG_RE` looser than CI's | Tightened to `^v[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$`; research/implementation docs updated |
| 7 | nit | Relative prefix left relative | `case $prefix in /*) ;; *) prefix="$PWD/$prefix";; esac` |
| 8 | nit | Google setup lacked note on the unverified-app warning | One line: warning is expected for your own Testing-mode client; check app name and scopes |

No round 2 needed.
