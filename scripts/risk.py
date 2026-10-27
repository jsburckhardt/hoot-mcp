"""Classify a change's review tier from the paths it touches (REVIEW.md).

The change sets the tier, not the author. Highest tier of any touched path wins;
unknown paths default to MEDIUM. Usage: ``python scripts/risk.py [base]`` (default
``origin/main``) prints ``low``, ``medium`` or ``high`` and the paths that decided it.
"""

from __future__ import annotations

import subprocess
import sys
from fnmatch import fnmatch

HIGH = (
    "src/hoot/auth/*",
    "src/hoot/tools/registry.py",
    "src/hoot/server.py",
    "src/hoot/content/*",
    "src/hoot/logging.py",
    "src/hoot/graph/client.py",
    "src/hoot/graph/validation.py",
    "src/hoot/config.py",
    "pyproject.toml",
    "uv.lock",
    ".github/*",
    ".devcontainer/*",
    "justfile",
    "scripts/*",
    "REVIEW.md",
    "AGENTS.md",
    "docs/architecture/adrs/*",
)
LOW = (
    "docs/work/*",
    "docs/architecture/overview.md",
    "docs/architecture/core-components/*",
    "README.md",
    "llms.txt",
    "tests/*",
)
ORDER = {"low": 0, "medium": 1, "high": 2}


def tier_of(path: str) -> str:
    if any(fnmatch(path, p) for p in HIGH):
        return "high"
    if any(fnmatch(path, p) for p in LOW):
        return "low"
    return "medium"


def classify(paths: list[str]) -> tuple[str, list[str]]:
    if not paths:
        return "low", []
    tiers = {p: tier_of(p) for p in paths}
    top = max(tiers.values(), key=ORDER.__getitem__)
    return top, sorted(p for p, t in tiers.items() if t == top)


def main(argv: list[str]) -> int:
    base = argv[1] if len(argv) > 1 else "origin/main"
    out = subprocess.run(  # noqa: S603
        ["git", "diff", "--name-only", f"{base}...HEAD"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    tier, why = classify([line for line in out.splitlines() if line])
    print(tier)
    for p in why:
        print(f"  {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
