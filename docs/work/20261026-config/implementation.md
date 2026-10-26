Status: done

# Implementation — #3

Files: `src/hoot/config.py`, `tests/test_config.py`.
- Whitespace-only/empty env values are treated as unset (defaults apply).
- `HOOT_LOG_LEVEL` is case-insensitive, normalised to upper case.
- `HOOT_KEYRING_TIMEOUT` rejects NaN/inf and values outside 0.5..60.
- `required_scopes` raises `ConfigError` on unknown capability names.
- Branch coverage measured ad hoc in devcontainer (`uv run --with coverage coverage run --branch`): 101 stmts, 26 branches, 100%. Coverage is not a project dependency.
- `just verify` step `git diff --check` fails inside the devcontainer for git worktrees (`.git` file points at host path); ran it on host, all other steps in container.
