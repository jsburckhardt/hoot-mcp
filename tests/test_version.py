"""Version has a single source: pyproject.toml (read via importlib.metadata)."""

import tomllib
from importlib.metadata import version
from pathlib import Path

import hoot

ROOT = Path(__file__).resolve().parents[1]


def test_version_single_source() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected = pyproject["project"]["version"]
    assert version("hoot-mcp") == expected
    assert hoot.__version__ == expected


def test_no_hardcoded_version_in_package() -> None:
    src = (ROOT / "src" / "hoot" / "__init__.py").read_text(encoding="utf-8")
    assert "importlib.metadata" in src
    assert '__version__ = "0+unknown"' in src
