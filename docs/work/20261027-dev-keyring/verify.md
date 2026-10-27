Status: done

# Verify — #29
In a rebuilt devcontainer:
- `just dev-keyring` twice → same address `unix:path=/tmp/hoot-dev-runtime-1000/bus`.
- `keyring.get_keyring()` → SecretService `Keyring`, `is_secure_backend` = True; set/get/delete round-trip ok.
- Stored test value survived `devcontainer up --remove-existing-container` (named volume).
- `just live status` → "Not signed in. Run `hoot login`."; without the dev keyring `hoot status` refuses (no secure keyring) — opt-in confirmed.
- `just verify` green.
