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
                break
            continue
        if inside:
            if line.startswith("  ") and ":" in line:
                key, value = line.strip().split(":", 1)
                perms[key.strip()] = value.split("#")[0].strip()
            elif line.strip():
                break
    return perms


@pytest.mark.parametrize("name", ["ci.yml", "release.yml", "publish-pypi.yml", "security.yml"])
def test_actions_pinned_by_full_sha(name: str) -> None:
    uses = [m.group(1) for line in _lines(name) if (m := USES.match(line))]
    assert uses, f"{name}: no actions found"
    bad = [u for u in uses if not PINNED.match(u)]
    assert not bad, f"{name}: actions not pinned by 40-hex SHA: {bad}"


def _jobs(lines: list[str]) -> dict[str, list[str]]:
    """Map job id -> its lines (jobs are 2-space-indented keys under top-level ``jobs:``)."""
    jobs: dict[str, list[str]] = {}
    current: str | None = None
    inside = False
    for line in lines:
        if line.startswith("jobs:"):
            inside = True
            continue
        if not inside:
            continue
        if line.strip() and not line.startswith(" "):
            break
        if re.match(r"^  [\w-]+:\s*$", line):
            current = line.strip().rstrip(":")
            jobs[current] = []
        elif current is not None:
            jobs[current].append(line)
    return jobs


def _run_blocks(lines: list[str]) -> list[str]:
    """Text of every ``run:`` step (inline or block scalar)."""
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", lines[i])
        i += 1
        if not m:
            continue
        indent, rest = len(m.group(1)), m.group(2)
        if rest and rest[0] not in "|>":
            blocks.append(rest)
            continue
        body = []
        while i < len(lines) and (
            not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent
        ):
            body.append(lines[i])
            i += 1
        blocks.append("\n".join(body))
    return blocks


ALL = ["ci.yml", "release.yml", "publish-pypi.yml", "security.yml"]


@pytest.mark.parametrize("name", ["ci.yml", "release.yml"])
def test_default_permissions_read_only(name: str) -> None:
    assert _top_permissions(_lines(name)) == {"contents": "read"}


def test_publish_default_permissions_empty() -> None:
    assert _top_permissions(_lines("publish-pypi.yml")) == {"*": "{}"}


def _job_permissions(job: list[str]) -> dict[str, str]:
    """``permissions:`` block of one job (lines from ``_jobs``; keys are 4-space-indented)."""
    return _top_permissions([line[4:] for line in job if line.startswith("    ")])


def test_security_scan_and_report_split() -> None:
    lines = _lines("security.yml")
    assert _top_permissions(lines) == {"*": "{}"}
    jobs = _jobs(lines)
    assert set(jobs) == {"scan", "report"}
    assert _job_permissions(jobs["scan"]) == {"contents": "read"}
    assert _job_permissions(jobs["report"]) == {"issues": "write"}
    assert "    if: failure()" in jobs["report"]
    scan, report = "\n".join(jobs["scan"]), "\n".join(jobs["report"])
    assert "persist-credentials: false" in scan
    assert "runCmd: just security" in scan and "issues:" not in scan
    # the issue-writing job runs no repo code and gets only issues: write
    assert "actions/checkout" not in report and "devcontainers/ci" not in report
    assert "needs: scan" in report and "issues: write" in report
    assert "contents:" not in report and "secrets." not in "\n".join(lines)


@pytest.mark.parametrize("name", ALL)
def test_no_expressions_in_run_blocks(name: str) -> None:
    """Expressions in shell are injection sinks: pass values (inputs, refs) via ``env:``."""
    bad = [b for b in _run_blocks(_lines(name)) if "${{" in b]
    assert not bad, f"{name}: ${{{{ }}}} inside run: blocks; use env:"


@pytest.mark.parametrize("name", ALL)
def test_inputs_only_via_env(name: str) -> None:
    for line in _lines(name):
        if "inputs." in line and "${{" in line:
            assert re.match(r"^\s+[A-Z_]+:\s*\$\{\{\s*inputs\.", line), f"{name}: {line.strip()}"


@pytest.mark.parametrize("name", ALL)
def test_contents_write_only_in_release_job(name: str) -> None:
    lines = _lines(name)
    allowed = _jobs(lines).get("release", []) if name == "release.yml" else []
    total = sum("contents: write" in line for line in lines)
    assert total == sum("contents: write" in line for line in allowed)
    if name == "release.yml":
        assert total == 1


@pytest.mark.parametrize("name", ALL)
def test_id_token_only_in_publish_and_attest_jobs(name: str) -> None:
    lines = _lines(name)
    job = {"publish-pypi.yml": "publish", "release.yml": "release"}.get(name)
    allowed = _jobs(lines).get(job, []) if job else []
    total = sum("id-token" in line for line in lines)
    assert total == sum("id-token" in line for line in allowed)
    if job:
        assert total == 1


@pytest.mark.parametrize("name", ALL)
def test_attestations_write_only_in_release_job(name: str) -> None:
    lines = _lines(name)
    allowed = _jobs(lines).get("release", []) if name == "release.yml" else []
    total = sum("attestations: write" in line for line in lines)
    assert total == sum("attestations: write" in line for line in allowed)
    assert total == (1 if name == "release.yml" else 0)


def test_release_attests_and_publish_verifies() -> None:
    release = "\n".join(_jobs(_lines("release.yml"))["release"])
    assert _job_permissions(_jobs(_lines("release.yml"))["release"]) == {
        "contents": "write",
        "id-token": "write",
        "attestations": "write",
    }
    assert "actions/attest-build-provenance@" in release
    publish = _jobs(_lines("publish-pypi.yml"))["publish"]
    assert "    environment: pypi" in [line.split("#")[0].rstrip() for line in publish]
    text = "\n".join(publish)
    assert text.count('gh attestation verify "$f" --repo "$GITHUB_REPOSITORY"') == 1
    assert "for f in dist/*.tar.gz dist/*.whl" in text
    assert '--source-ref "refs/tags/$TAG" --deny-self-hosted-runners' in text
    assert "TAG: ${{ inputs.tag }}" in text
    assert text.index("gh attestation verify") < text.index("pypa/gh-action-pypi-publish")


def test_release_build_and_release_split() -> None:
    jobs = _jobs(_lines("release.yml"))
    assert set(jobs) == {"build", "release"}
    build, release = "\n".join(jobs["build"]), "\n".join(jobs["release"])
    assert "fetch-depth: 0" in build and "persist-credentials: false" in build
    assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in build
    assert "devcontainers/ci@" in build and "contents: read" in build
    # the write-scoped job runs no repo code: no checkout, no devcontainer
    assert "actions/checkout" not in release and "devcontainers/ci" not in release
    assert "needs: build" in release and "sha256sum -c --strict SHA256SUMS" in release
    assert "--verify-tag" in release


TAG_RE = r"^v[0-9]+\.[0-9]+\.[0-9]+((a|b|rc)[0-9]+)?$"


@pytest.mark.parametrize("name", ["release.yml", "publish-pypi.yml"])
def test_pep440_tag_regex(name: str) -> None:
    assert TAG_RE in "\n".join(_lines(name))


def test_publish_guards() -> None:
    lines = _lines("publish-pypi.yml")
    text = "\n".join(lines)
    assert "contents: write" not in text
    assert "workflow_dispatch" in text
    assert "password:" not in text and "secrets." not in text
    assert "if: github.ref == 'refs/heads/main'" in "\n".join(_jobs(lines)["publish"])
    assert "gh run download" in text and "cmp -- build/SHA256SUMS release/SHA256SUMS" in text
