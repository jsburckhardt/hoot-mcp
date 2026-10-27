"""Workflow guard: every action pinned by full SHA; minimal token permissions (CC-ci).

Stdlib-only line scan (no YAML dependency).
"""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _lines(name: str) -> list[str]:
    return (WORKFLOWS / name).read_text(encoding="utf-8").splitlines()


def _top_permissions(lines: list[str]) -> dict[str, str]:
    perms: dict[str, str] = {}
    inside = False
    for line in lines:
        if line.startswith("permissions:"):
            inside = True
            rest = line.split(":", 1)[1].strip()
            if rest:
                perms["*"] = rest
            continue
        if inside:
            if line.startswith("  ") and ":" in line:
                key, value = line.strip().split(":", 1)
                perms[key.strip()] = value.split("#")[0].strip()
            elif line.strip():
                break
    return perms


@pytest.mark.parametrize("name", ["ci.yml", "release.yml", "publish-pypi.yml"])
def test_actions_pinned_by_full_sha(name: str) -> None:
    uses = [m.group(1) for line in _lines(name) if (m := USES.match(line))]
    assert uses, f"{name}: no actions found"
    bad = [u for u in uses if not PINNED.match(u)]
    assert not bad, f"{name}: actions not pinned by 40-hex SHA: {bad}"


@pytest.mark.parametrize("name", ["ci.yml", "release.yml"])
def test_default_permissions_read_only(name: str) -> None:
    assert _top_permissions(_lines(name)) == {"contents": "read"}


def test_release_write_only_in_release_job() -> None:
    text = "\n".join(_lines("release.yml"))
    assert text.count("contents: write") == 1
    assert "id-token" not in text
    assert "persist-credentials: false" in text


def test_publish_permissions_minimal() -> None:
    lines = _lines("publish-pypi.yml")
    assert _top_permissions(lines) == {"contents": "read", "id-token": "write"}
    text = "\n".join(lines)
    assert "contents: write" not in text
    assert "workflow_dispatch" in text
    assert "password:" not in text and "secrets." not in text
