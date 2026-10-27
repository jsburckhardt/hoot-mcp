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


def _modules() -> set[str]:
    pkg = ROOT / "src" / "hoot"
    out = set()
    for p in pkg.iterdir():
        if p.name.startswith(("_", ".")) or p.name == "py.typed":
            continue
        if (p.is_dir() and any(p.glob("*.py"))) or p.suffix == ".py":
            out.add(p.relative_to(ROOT).as_posix())
    return out


def _owned_patterns() -> list[str]:
    pats: list[str] = []
    for cc in ARCH.glob("core-components/CC-*.md"):
        for line in cc.read_text(encoding="utf-8").splitlines():
            if line.startswith("- **Owns paths:**"):
                pats += re.findall(r"`([^`]+)`", line)
    return pats


def test_every_module_is_owned_by_a_core_component() -> None:
    pats = _owned_patterns()

    def owned(mod: str) -> bool:
        return any(p == mod or p.rstrip("*").rstrip("/") == mod for p in pats)

    unowned = sorted(m for m in _modules() if not owned(m))
    assert not unowned, f"modules without an owning CC: {unowned}"


def test_every_module_is_listed_in_llms_txt() -> None:
    index = (ROOT / "llms.txt").read_text(encoding="utf-8")
    missing = sorted(m for m in _modules() if f"({m}" not in index)
    assert not missing, f"llms.txt is missing modules: {missing}"


def test_work_index_lists_every_work_item_without_status_column() -> None:
    work = ROOT / "docs" / "work"
    index = (work / "README.md").read_text(encoding="utf-8")
    folders = sorted(p.name for p in work.iterdir() if p.is_dir())
    missing = [f for f in folders if f"]({f}/)" not in index]
    assert not missing, f"docs/work/README.md is missing work items: {missing}"
    assert "| Status |" not in index, "status belongs in GitHub, not in the work index"
