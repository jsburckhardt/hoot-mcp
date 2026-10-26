import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCH = ROOT / "docs" / "architecture"
LINK = re.compile(r"\]\(([^)]+)\)")


def _local_links(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    return {t for t in LINK.findall(text) if "://" not in t and not t.startswith("#")}


def _arch_docs() -> set[str]:
    docs = list(ARCH.glob("adrs/ADR-*.md")) + list(ARCH.glob("core-components/CC-*.md"))
    return {p.relative_to(ROOT).as_posix() for p in docs}


def test_llms_txt_structure() -> None:
    lines = (ROOT / "llms.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("# ")
    assert any(line.startswith("> ") for line in lines[1:4])
    h2 = [line for line in lines if line.startswith("## ")]
    assert h2[-1] == "## Optional"


def test_llms_txt_local_links_resolve() -> None:
    missing = [t for t in _local_links(ROOT / "llms.txt") if not (ROOT / t).exists()]
    assert not missing, f"llms.txt has dangling links: {missing}"


def test_llms_txt_architecture_links_match_files() -> None:
    linked = {t for t in _local_links(ROOT / "llms.txt") if re.search(r"/(ADR|CC)-[^/]+\.md$", t)}
    assert linked == _arch_docs()


def test_architecture_indexes_match_files() -> None:
    for folder, prefix in (("adrs", "ADR-"), ("core-components", "CC-")):
        index = ARCH / folder / "README.md"
        linked = {t for t in _local_links(index) if t.startswith(prefix)}
        on_disk = {p.name for p in (ARCH / folder).glob(f"{prefix}*.md")}
        assert linked == on_disk, f"{index} out of sync"


def test_agents_md_exists() -> None:
    assert (ROOT / "AGENTS.md").is_file()
