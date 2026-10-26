Status: done

# Implementation — #6

Files: `src/hoot/auth/{__init__,core,store,errors}.py`, `src/hoot/cli.py`, `tests/auth/{__init__,conftest,fakes,test_auth}.py`, `tests/test_cli.py`, `pyproject.toml`, `uv.lock`, CC-auth, CC-cli, llms.txt, AGENTS.md.

Decisions / deviations:
- Scopes passed to MSAL exclude `offline_access`/`openid`/`profile` (MSAL rejects them and adds them itself).
- `granted_scopes` and `status` read the persisted MSAL cache (AccessToken `target` = response `scope`) — no network; `status` does not refresh, so expiry shown is that of the cached access token.
- The asyncio lock is kept per event loop (WeakKeyDictionary) so the module works across `asyncio.run` calls; within one loop it is a single lock.
- Extra error codes beyond `auth_required`: `keyring_insecure`, `login_failed`, `auth_failed` (unexpected MSAL/network exception — not a re-login prompt). All messages fixed, raised `from None`.
- Keyring timeout runs the call in a daemon thread; on timeout the thread is abandoned.
- Insecure-backend detection: `fail`, `null`, class/module name containing `plaintext`, `file` or `keyrings.alt`, priority ≤ 0, chainers empty or containing any insecure backend.
- CLI: `login` prompt/result on stderr; `status`/`logout` on stdout. `serve` slot marked in `COMMANDS` for #7.
- Tests: fake MSAL app over a real `SerializableTokenCache` seeded via `cache.add`; in-memory `KeyringBackend` (priority 10); autouse fixture blocks socket connects.
- `just verify` git step fails inside worktree containers; `git diff --check` ran on host, all other recipes in the container.
