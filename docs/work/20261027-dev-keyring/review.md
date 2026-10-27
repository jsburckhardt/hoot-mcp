Status: done

# Review — #29 (round 1)
0 blockers, 2 majors, 7 minors — resolved:
1. `just live` ignored script failure → bash recipe with `set -euo pipefail`.
2. `--start` might miss `--unlock` daemon → `XDG_RUNTIME_DIR` set; explicit `Locked` check, fail if locked.
3. Running ≠ unlocked → restart daemon + unlock when locked.
4. Concurrent start race → `flock`.
5. Predictable /tmp dir → owner/symlink check.
6. Password on same volume → documented as dev-only, not a security boundary.
7. Global volume / UID drift → per-container volume `hoot-dev-keyring-${devcontainerId}`; reset documented.
8. apt unpinned → `DEBIAN_FRONTEND=noninteractive`; accepted gap recorded in ADR.
9. Trailing newline in password → stripped.

Found while verifying the fixes: daemons inherited the flock fd and held the lock forever (second run hung) → `9>&-` on daemon launches; `--start` stderr noise silenced. Re-verified: concurrent runs, daemon restart, persistence across rebuild.
