# hoot-mcp

Small, auditable [MCP](https://modelcontextprotocol.io) server that gives an agent
access to a **personal Microsoft account** (Outlook.com / Hotmail) via Microsoft Graph.
Read-only by default; write capabilities are opt-in.

> Status: pre-alpha, under construction. Not usable yet.

## Development

Everything runs inside the devcontainer. Commands live in the `justfile`:

- `just setup` – install pinned dependencies
- `just verify-focused` – lint, type-check, tests
- `just verify` – full gate (format, lint, types, tests, build)

See `docs/architecture/` for decisions and components and `docs/work/` for work items.
