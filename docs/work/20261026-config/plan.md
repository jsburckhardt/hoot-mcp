Status: done

# Plan — #3

| AC | Task | Evidence |
|---|---|---|
| Typed immutable config from env | `Config` frozen dataclass + `load_config(env=None)` | `test_defaults`, `test_immutable` |
| Strict validation, secret-free errors | per-var parsers raising `ConfigError` naming the var only | `test_invalid_values_name_var_without_echo` |
| Client ID required lazily, GUID | `Config.require_client_id()` | `test_require_client_id_missing` |
| Capabilities → scopes per ADR | `enabled_capabilities`, `required_scopes` | `test_capabilities_and_scopes_*` |
| 100% branch coverage | tests | `coverage run --branch` report 100% |
