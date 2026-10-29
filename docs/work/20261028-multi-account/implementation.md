Status: done

# #38 Implementation
- `src/hoot/config.py`: `HOOT_ACCOUNT` → `Config.account`; `ACCOUNT_RE`, `ACCOUNT_RULE`, `validate_account`.
- `src/hoot/auth/store.py`: `entry_name` (`«cid»` / `«cid»:«name»`, re-validates), `index_name` (`«cid»/index`),
  `load/save/delete` take `account`; index updated inside the same keyring worker call; `list_accounts`;
  `save(update_index=False)` for refresh write-backs.
- `src/hoot/auth/core.py`: all functions use `config.account`; `login(expect=)` checks before any write;
  `known_accounts`, `has_legacy_entry`; `_named` re-raises `AuthError` with the account.
- `src/hoot/auth/errors.py`: `AuthError(code, account=None)`; new code `account_mismatch`.
- `src/hoot/cli.py`: `--account` (login/logout/status), `--expect` (login); status listing; handlers take args.
- `src/hoot/tools/base.py`: shared `auth_required_message(account)` used by mail and calendar tools.
- `src/hoot/server.py`: logs the bound account name at INFO; docstring states the binding.
- Tests: `tests/auth/test_accounts.py` (new), additions in tests/test_cli.py, tests/test_config.py,
  tests/tools/test_mail.py, tests/tools/test_calendar.py.
- Docs: ADR-20261028-multi-account (+ index, llms.txt, auth-token-storage amendment), CC-auth/config/cli,
  threat model T2a, README "Multiple accounts" (+ migration, `HOOT_ACCOUNT` row), CHANGELOG 0.2.0, version 0.2.0.
