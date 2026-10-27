import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "risk", Path(__file__).resolve().parent.parent / "scripts" / "risk.py"
)
assert _spec and _spec.loader
risk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(risk)


@pytest.mark.parametrize(
    ("path", "tier"),
    [
        ("src/hoot/auth/core.py", "high"),
        ("src/hoot/tools/registry.py", "high"),
        ("src/hoot/content/sanitiser.py", "high"),
        ("uv.lock", "high"),
        (".github/workflows/ci.yml", "high"),
        (".devcontainer/dev-keyring.sh", "high"),
        ("docs/architecture/adrs/ADR-x.md", "high"),
        ("REVIEW.md", "high"),
        ("src/hoot/tools/mail.py", "medium"),
        ("tests/fixtures/graph/mail/x.json", "low"),
        ("docs/work/README.md", "low"),
        ("llms.txt", "low"),
        ("something/new.py", "medium"),
    ],
)
def test_tier_of(path: str, tier: str) -> None:
    assert risk.tier_of(path) == tier


def test_highest_tier_wins() -> None:
    assert risk.classify(["docs/work/a.md", "src/hoot/tools/mail.py"])[0] == "medium"
    tier, why = risk.classify(["docs/work/a.md", "src/hoot/auth/store.py"])
    assert tier == "high"
    assert why == ["src/hoot/auth/store.py"]


def test_empty_change_is_low() -> None:
    assert risk.classify([]) == ("low", [])
