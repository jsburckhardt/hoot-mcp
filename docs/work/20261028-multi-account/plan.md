Status: done

# #38 Multi-account (v0.2)
Research folded in (research.md skipped: spec fully given in issue #38; keyring API constraints known from #6 —
`keyring` cannot enumerate entries portably, hence an explicit index).

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | `--account NAME` on login/status/logout; name regex, no echo, path/colon injection rejected | tests/test_cli.py, tests/auth/test_accounts.py (`test_bad_account_names_rejected_everywhere`) |
| AC-2 | Keyring entry per (client id, account): `«cid»:«name»`; legacy = `«cid»` | `test_named_login_stores_own_entry_and_index`, `test_legacy_login_does_not_touch_index` |
| AC-3 | `HOOT_ACCOUNT` binds serve; no fallback; `auth_required` names the account | `test_bound_account_*`, `test_legacy_server_never_reads_named_entries`, `test_serve_bound_to_hoot_account`, tool tests in tests/tools |
| AC-4 | `--expect` mismatch stores nothing, index unchanged; case-insensitive match | `test_expect_mismatch_stores_nothing`, `test_expect_match_is_case_insensitive`, `test_cli_login_expect_mismatch_exit_1_stores_nothing` |
| AC-5 | Non-secret index `«cid»/index` kept consistent on login/logout; corrupt index ignored | `test_logout_*`, `test_corrupt_index_is_ignored_and_never_trusted` |
| AC-6 | `hoot status` lists accounts → address, no secrets; v0.1 output when only legacy | `test_status_lists_accounts_without_secrets`, existing `test_status_output` |
| AC-7 | `HOOT_ACCOUNT` config validation | tests/test_config.py |
| AC-8 | ADR-20261028-multi-account; CC-auth/config/cli; threat model; README section + migration; 0.2.0 + CHANGELOG | files, tests/test_llms_txt.py, tests/test_version.py |

Single wave, one agent (shared files: cli.py, store.py, docs indexes).
