Status: done

# #11 Implementation
- Rewrote `README.md` for v0.1.0; added `docs/threat-model.md`.
- Linked the threat model from `llms.txt` (Start here) and `AGENTS.md`; added work-item row.
- No code changes. Not touched (owned by #12): `.github/`, version, CHANGELOG.
- Facts cross-checked against code: error codes/messages (`auth/errors.py`), limits
  (`content/sanitiser.py`, tools), envelope field keys (`tools/mail.py`), consent URL (`auth/core.py`).
- Uncertain: Entra portal menu labels may drift; `requirements.lock` asset name depends on #12.

- Owner request: README MCP client samples for Hermes (with `tools.include` allowlist, prompts/resources off — keys verified against Hermes `mcp_tool_registration._make_tool_filter`) and GitHub Copilot CLI (`~/.copilot/mcp-config.json`, `type: local`, explicit `tools` list, `${VAR}` env expansion — per GitHub Copilot CLI docs).
