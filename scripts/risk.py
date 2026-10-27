"""Classify a change's review tier (REVIEW.md). The change sets the tier, not the author.

Fail-safe rules:
- Every touched path counts (renames disabled, so a move counts as delete + add).
- Highest tier wins. ``src/hoot/**`` defaults to HIGH except an explicit MEDIUM list; any
  other unknown path is MEDIUM. LOW is a short explicit list.
- Modifying or deleting tests is never LOW; security-guarding tests are HIGH.
- Deletions outside ``docs/work/``, mode changes, symlinks and submodules are HIGH.
- Added product-code lines mentioning scopes, write verbs, tokens or keyrings escalate to HIGH.
- An empty diff is an error (exit 2), never LOW.

Usage: ``python scripts/risk.py [base]`` (default ``origin/main``); the merge-base with HEAD is
used. Prints ``risk-tier: <tier>`` and the paths/reasons that decided it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass

ORDER = {"low": 0, "medium": 1, "high": 2}

HIGH_PREFIXES = (
    "src/hoot/",  # product code defaults to HIGH; MEDIUM_SRC lists the exceptions
    ".github/",
    ".devcontainer/",
    "scripts/",
    "docs/architecture/adrs/",
    "docs/architecture/core-components/",  # agents treat CC rules as instructions
    "tests/auth/",
    "tests/content/",
)
HIGH_FILES = frozenset(
    {
        "pyproject.toml",
        "uv.lock",
        "justfile",
        "agents.md",
        "review.md",
        "llms.txt",
        "security.md",
        ".gitignore",
        ".python-version",
        "license",
        "tests/test_llms_txt.py",
        "tests/test_risk.py",
        "tests/test_logging.py",
        "tests/test_no_telemetry.py",
        "tests/test_record_fixture.py",
        "tests/test_server.py",
    }
)
HIGH_TEST_MARKERS = ("conftest.py", "fakes.py", "injection", "leak")
MEDIUM_SRC = frozenset(
    {
        "src/hoot/tools/mail.py",
        "src/hoot/tools/calendar.py",
        "src/hoot/tools/_meta.py",
        "src/hoot/graph/query.py",
    }
)
LOW_PREFIXES = ("docs/work/",)
LOW_FILES = frozenset({"readme.md", "docs/architecture/overview.md"})

ESCALATE = re.compile(
    r"(?i)\b(scopes?|readwrite|mail\.send|tokens?|keyring|secret|password|"
    r"post|patch|put|delete|hoot_allow_\w+|allow_\w+)\b"
)
SPECIAL_MODES = frozenset({"120000", "160000"})  # symlink, submodule


@dataclass(frozen=True)
class Change:
    status: str  # A, M, D, T, ...
    path: str
    old_mode: str = "100644"
    new_mode: str = "100644"


def path_tier(path: str, *, added: bool) -> str:
    p = path.lower()
    if p in MEDIUM_SRC:
        return "medium"
    if p in HIGH_FILES or p.startswith(HIGH_PREFIXES):
        return "high"
    if p.startswith("tests/"):
        if any(m in p for m in HIGH_TEST_MARKERS):
            return "high"
        return "low" if added else "medium"
    if p in LOW_FILES or p.startswith(LOW_PREFIXES):
        return "low"
    return "medium"


def change_tier(c: Change) -> tuple[str, str]:
    if c.old_mode in SPECIAL_MODES or c.new_mode in SPECIAL_MODES:
        return "high", "symlink/submodule"
    if c.status == "T" or (c.status == "M" and c.old_mode != c.new_mode):
        return "high", "mode change"
    if c.status == "D" and not c.path.lower().startswith(LOW_PREFIXES):
        return "high", "deletion"
    return path_tier(c.path, added=c.status == "A"), "path"


def classify(
    changes: Sequence[Change], added_src_lines: Sequence[str] = ()
) -> tuple[str, list[str]]:
    if not changes:
        raise ValueError("empty diff: refusing to classify")
    found = [(t, f"{c.path} ({why})") for c in changes for t, why in [change_tier(c)]]
    if any(ESCALATE.search(line) for line in added_src_lines):
        found.append(("high", "added src lines mention scopes/write verbs/tokens/keyring"))
    top = max((t for t, _ in found), key=ORDER.__getitem__)
    return top, sorted(r for t, r in found if t == top)


def parse_raw(raw: str) -> list[Change]:
    """Parse ``git diff --raw --no-renames -z`` output."""
    parts = raw.split("\0")
    out: list[Change] = []
    i = 0
    while i < len(parts) - 1:
        meta = parts[i]
        if not meta.startswith(":"):
            i += 1
            continue
        old_mode, new_mode, _old, _new, status = meta[1:].split()
        out.append(Change(status[0], parts[i + 1], old_mode, new_mode))
        i += 2
    return out


def _git(*args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def main(argv: list[str]) -> int:
    base = argv[1] if len(argv) > 1 else "origin/main"
    mb = _git("merge-base", base, "HEAD").strip()
    changes = parse_raw(_git("diff", "--raw", "--no-renames", "-z", f"{mb}..HEAD"))
    added = [
        line[1:]
        for line in _git("diff", "--no-renames", "-U0", f"{mb}..HEAD", "--", "src/").splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    try:
        tier, why = classify(changes, added)
    except ValueError as exc:
        print(f"risk-tier: error ({exc})", file=sys.stderr)
        return 2
    print(f"risk-tier: {tier}  (base {mb[:12]})")
    for reason in why:
        print(f"  {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
