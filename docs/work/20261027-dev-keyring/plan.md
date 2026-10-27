Status: done

# #29 Opt-in dev keyring
Research folded in: host keyring sharing (mount host D-Bus) rejected — exposes all host secrets (e.g. gh tokens) to dependency code. Chosen: isolated gnome-keyring on a private bus.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | dbus, gnome-keyring, libsecret-tools in image; nothing auto-starts | Dockerfile; plain `hoot status` still refuses (no keyring) |
| AC-2 | `just dev-keyring` idempotent, random 0600 password | ran twice, same bus |
| AC-3 | `just live` → hoot accepts backend | `is_secure_backend` True; `just live status` → "Not signed in" |
| AC-4 | named volume persistence, host bus never mounted | value survived `--remove-existing-container` |
| AC-5 | ADR amendment, CC-dev-environment, AGENTS.md; `just verify` green | docs + verify.md |
