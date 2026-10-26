Status: done

# Plan — #6

| AC | Task | Evidence |
|---|---|---|
| AC-1 | `msal==1.39.0`, `keyring==25.7.0` pinned via `uv add` | pyproject.toml, uv.lock; `uv lock --check` |
| AC-2 | Device code login, consumers authority, `enable_pii_log=False`, prompt = URI + code only | `test_login_device_flow_stores_cache_only_in_keyring`, `test_build_app_uses_consumers_authority_and_no_pii` |
| AC-3 | Cache only in keyring `hoot-mcp`/client id; insecure backends refused | `test_insecure_backends_refused`, `test_chainer_policy` |
| AC-4 | Keyring timeout/error → `auth_required` | `test_keyring_timeout_is_auth_required`, `test_keyring_error_is_auth_required_without_detail` |
| AC-5 | `get_access_token`: to_thread + lock, single refresh, write-back only on change | `test_concurrent_calls_serialised_single_refresh`, `test_get_access_token_from_cache_no_write_back`, `test_get_access_token_refresh_writes_back` |
| AC-6 | invalid_grant / interaction_required / no account → `auth_required` | `test_silent_errors_map_to_auth_required`, `test_get_access_token_not_signed_in`, `test_silent_none_maps_to_auth_required` |
| AC-7 | `granted_scopes` from MSAL result scope; `status` warnings | `test_granted_scopes_from_cached_result`, `test_status_warns_*` |
| AC-8 | No token text in stdout/stderr/logs/exceptions | autouse caplog check + `_assert_no_secrets` in auth tests; CLI tests |
| AC-9 | CLI `login|logout|status`, argparse, exit codes 0/1/2, `setup_logging`, slot for `serve` (#7) | tests/test_cli.py |
| AC-10 | CC-auth/CC-cli interfaces, llms.txt, AGENTS.md updated | diff |

Single wave, single implementer (no parallelism needed).
