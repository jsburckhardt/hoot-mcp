Status: done

# Research — #3 Config settings model

Binding: CC-config, ADR scope-capability-model (capability→scope table, flags exact true/false), ADR auth-token-storage (client ID from `HOOT_CLIENT_ID`, keyring timeout default 5 s), ADR errors-logging (no secrets in messages).
Findings: stdlib suffices — frozen `dataclass`, `zoneinfo` (ZoneInfo raises `ZoneInfoNotFoundError`/`ValueError` for bad keys), `re` for GUID. No new deps.
