import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "risk", Path(__file__).resolve().parent.parent / "scripts" / "risk.py"
)
assert _spec and _spec.loader
risk = importlib.util.module_from_spec(_spec)
sys.modules["risk"] = risk  # dataclasses need the module registered
_spec.loader.exec_module(risk)
Change = risk.Change


@pytest.mark.parametrize(
    ("path", "added", "tier"),
    [
        ("src/hoot/auth/core.py", False, "high"),
        ("src/hoot/tools/registry.py", False, "high"),
        ("src/hoot/cli.py", False, "high"),
        ("src/hoot/tools/deps.py", False, "high"),
        ("src/hoot/newmodule.py", True, "high"),
        ("src/hoot/tools/mail.py", False, "medium"),
        ("src/hoot/graph/query.py", False, "medium"),
        ("uv.lock", False, "high"),
        (".github/workflows/ci.yml", False, "high"),
        (".GitHub/workflows/ci.yml", False, "high"),
        ("Justfile", False, "high"),
        (".devcontainer/dev-keyring.sh", False, "high"),
        ("docs/architecture/adrs/ADR-x.md", False, "high"),
        ("docs/architecture/core-components/CC-auth.md", False, "high"),
        ("llms.txt", False, "high"),
        ("REVIEW.md", False, "high"),
        ("SECURITY.md", False, "high"),
        (".gitignore", False, "high"),
        ("tests/auth/test_auth.py", True, "high"),
        ("tests/content/test_sanitiser.py", False, "high"),
        ("tests/tools/conftest.py", True, "high"),
        ("tests/tools/fakes.py", False, "high"),
        ("tests/fixtures/graph/mail/message_injection.json", True, "high"),
        ("tests/test_llms_txt.py", False, "high"),
        ("tests/test_record_fixture.py", True, "high"),
        ("tests/tools/test_mail.py", False, "medium"),
        ("tests/tools/test_new_case.py", True, "low"),
        ("tests/fixtures/graph/mail/new.json", True, "low"),
        ("docs/work/README.md", False, "low"),
        ("docs/architecture/overview.md", False, "low"),
        ("README.md", False, "low"),
        ("something/new.py", True, "medium"),
    ],
)
def test_path_tier(path: str, added: bool, tier: str) -> None:
    assert risk.path_tier(path, added=added) == tier


def test_highest_tier_wins_and_reports_reason() -> None:
    tier, why = risk.classify(
        [Change("M", "docs/work/a.md"), Change("M", "src/hoot/auth/store.py")]
    )
    assert tier == "high"
    assert why == ["src/hoot/auth/store.py (path)"]
    assert (
        risk.classify([Change("M", "docs/work/a.md"), Change("M", "src/hoot/tools/mail.py")])[0]
        == "medium"
    )


def test_empty_diff_is_an_error_not_low() -> None:
    with pytest.raises(ValueError):
        risk.classify([])


def test_deletions_mode_changes_and_symlinks_are_high() -> None:
    assert risk.classify([Change("D", "tests/tools/test_mail.py")])[0] == "high"
    assert risk.classify([Change("D", "docs/work/old/plan.md")])[0] == "low"
    assert risk.classify([Change("M", "docs/work/x.sh", "100644", "100755")])[0] == "high"
    assert risk.classify([Change("A", "docs/work/link", "000000", "120000")])[0] == "high"
    assert risk.classify([Change("T", "docs/work/x")])[0] == "high"


def test_move_counts_both_paths() -> None:
    raw = (
        ":100644 000000 aaa 000 D\0src/hoot/auth/store.py\0"
        ":000000 100644 000 bbb A\0tests/fixtures/x.py\0"
    )
    changes = risk.parse_raw(raw)
    assert [c.path for c in changes] == ["src/hoot/auth/store.py", "tests/fixtures/x.py"]
    assert risk.classify(changes)[0] == "high"


@pytest.mark.parametrize(
    "line",
    [
        'scopes = ["Calendars.ReadWrite"]',
        "await graph.post(path)",
        "token = x",
        "HOOT_ALLOW_MAIL_SEND",
    ],
)
def test_escalating_src_lines(line: str) -> None:
    assert risk.classify([Change("M", "src/hoot/tools/mail.py")], [line])[0] == "high"


def test_plain_src_lines_do_not_escalate() -> None:
    assert risk.classify([Change("M", "src/hoot/tools/mail.py")], ["limit = 20"])[0] == "medium"
