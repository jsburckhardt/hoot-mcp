# CC-cli: Command-line interface

- **Status:** Draft
- **Type:** component
- **Owns paths:** `src/hoot/cli.py`, `tests/test_cli.py`
- **Related ADRs:** ADR-20261026-stdio-transport, ADR-20261026-auth-token-storage

## Purpose
User entry point: `hoot login | logout | status | serve | --version`.

## Touch triggers
New work touches this component if it:
- adds/changes a subcommand or its output

## Rules
- MUST use stdlib argparse (no CLI dependency)
- `serve` MUST keep stdout protocol-only
- MUST NOT print token material

## Interfaces
Console script `hoot` → `hoot.cli:main(argv) -> int`.

## Expectations & invariants
- Exit codes: 0 ok, 1 runtime error, 2 usage

## Testing
`just test`.

## Exceptions
- Deviations require an ADR update approved by the owner.
