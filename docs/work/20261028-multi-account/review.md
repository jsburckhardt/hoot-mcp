Status: done

# Review — #38 (round 1)

| # | Finding | Resolution |
|---|---|---|
| 1 | Tests did not prove isolation: seeded accounts shared one access token; the fake refresh added a second account (`uid-1`) to the cache | Seeded accounts get distinct access tokens (`SECRET-AT-«uid»`); `test_bound_account_returns_its_own_cached_token` asserts each binding (default/personal/work) returns its own. Fake refresh now keeps the cached account's uid/username and can return a distinct token; `test_bound_account_reads_and_writes_only_its_entry` asserts the refreshed token, exactly one cached account with the same uid/address, other entries byte-identical. |
| 2 | A refresh write-back could resurrect an entry removed by a concurrent `hoot logout` | `store.save(update_index=False)` writes only if the entry still exists, checked inside the same keyring worker call; otherwise the write is dropped and `auth_required` (naming the account) is raised. Tests: `test_refresh_after_logout_does_not_resurrect_entry` (logout during refresh), `test_refresh_write_back_requires_existing_entry` (named + legacy). |
| 3 | A malformed `HOOT_ACCOUNT` broke `login`/`logout`/`status` | `load_config(parse_account=False)` for those commands; only `serve` parses/validates it. Test: `test_malformed_hoot_account_does_not_break_account_commands` (all three exit 0; `serve` still exits 1). |
| 4 | No hint when `HOOT_ACCOUNT` is set but ignored | Stderr warning for login/logout/status when `HOOT_ACCOUNT` is set and `--account` is missing or different; names only, invalid values shown as `(invalid name)`. Test: `test_warns_when_hoot_account_differs_from_flag` (missing / different / same → no warning). |
| 5 | Logout messages did not name the account | `Signed out (account «name»): …` / `Not signed in (account «name»).`; unnamed account labelled `(default)` when named accounts exist, v0.1 wording otherwise. Test: `test_cli_logout_names_default_when_named_accounts_exist`. |
| 6 | Concurrent-login index race undocumented | ADR Consequences documents it. Login now re-reads the index after writing its entry and merges its name back (one retry), and rewrites a corrupt index canonically. Tests: `test_login_re_merges_index_overwritten_by_concurrent_login`, `test_login_repairs_corrupt_or_missing_index`. |
| 7 | `status` silent when the index is corrupt | If the index entry exists but yields no valid name, `status` prints a `Note:` that named accounts cannot be listed (keyring not enumerable) and points to `hoot status --account NAME` / `hoot login --account NAME`. A missing index keeps v0.1 output. ADR + CC-cli updated. Test: `test_status_notes_unreadable_index`. |
| 8 | `has_legacy_entry` loads a secret | Documented as presence check only (value compared with None and discarded). Loading is unavoidable through the `keyring` API (no exists call). |
| 9 | Threat model silent on addresses in output | T2a: addresses appear in `hoot status`/`hoot login` terminal output only; `serve` logs only the account name, tool errors carry names only. |
| 10 | README migration removes legacy before checking; `auth_required_message` duplicated via mail import | README: `hoot status --account personal` before `hoot logout`. `auth_required_message`/`AUTH_REQUIRED_MESSAGE` moved to `hoot.tools.base`, imported by mail and calendar (test asserts the same object). |

Not applied: none. Gates (devcontainer): `uv lock --check`, format-check, lint, mypy, tests (1008 passed), build — all green; `git diff --check` clean on host.

## Round 2
No blockers/majors. Accepted residual: cross-process logout vs refresh check-then-write window (keyring has no compare-and-set); index staleness under concurrent logins (documented; `login --account` repairs).
