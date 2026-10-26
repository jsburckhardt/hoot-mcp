from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCH = ROOT / "docs" / "architecture"


def test_llms_txt_references_every_adr_and_core_component() -> None:
    index = (ROOT / "llms.txt").read_text(encoding="utf-8")
    docs = sorted(ARCH.glob("adrs/ADR-*.md")) + sorted(ARCH.glob("core-components/CC-*.md"))
    assert docs, "no architecture docs found"
    missing = [
        p.relative_to(ROOT).as_posix() for p in docs if p.relative_to(ROOT).as_posix() not in index
    ]
    assert not missing, f"llms.txt is missing: {missing}"


def test_agents_md_exists() -> None:
    assert (ROOT / "AGENTS.md").read_text(encoding="utf-8").startswith("# AGENTS.md")
