Status: done

# #11 README and threat model
Research folded in (docs-only; `research.md` skipped): sources are ADRs auth-token-storage,
scope-capability-model, untrusted-content, errors-logging, release-telemetry and CC-config/CC-cli/
CC-dev-environment; Hermes `mcp_servers` format checked against the Hermes MCP docs.

| AC | Deliverable | Evidence |
|---|---|---|
| AC-1 | README: why/security posture, status, tools+scopes, quick start (app registration, pinned install, keyring, login/status/logout, Hermes + generic MCP config) | `README.md` |
| AC-2 | README: config table (all `HOOT_*` from CC-config), capability table incl. v2 flag, envelope example (fake data) + system-prompt advice, troubleshooting, development, security, license | `README.md` |
| AC-3 | Threat model: assets, actors, trust boundaries, threats→mitigations→residual, out of scope, assumptions | `docs/threat-model.md` |
| AC-4 | Threat model linked from llms.txt (Start here) and AGENTS.md; llms.txt link test green | `just verify` |
| AC-5 | No personal data: placeholders only (`<your-client-id>`) | review of diff |
