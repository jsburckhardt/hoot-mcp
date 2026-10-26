from __future__ import annotations

import pytest

from hoot.graph import GraphError, search_term, validate_id


@pytest.mark.parametrize(
    ("raw", "encoded"),
    [
        ("AAMkAD=", "AAMkAD%3D"),
        ("a+b/c_d-e", "a%2Bb%2Fc_d-e"),
        ("x" * 512, "x" * 512),
    ],
)
def test_validate_id_ok(raw: str, encoded: str) -> None:
    assert validate_id(raw) == encoded


@pytest.mark.parametrize(
    "raw", ["", "x" * 513, "a b", "a?b", "a#b", "a%2e", "../x", "a\nb", "é", "a.b", 'a"b']
)
def test_validate_id_rejects(raw: str) -> None:
    with pytest.raises(GraphError) as ei:
        validate_id(raw)
    assert ei.value.code == "invalid_input"


def test_search_term_ok() -> None:
    assert search_term("  quarterly report ") == "quarterly report"


@pytest.mark.parametrize(
    "raw", ["", "   ", 'a"b', "a\x00b", "a\nb", "a\u202eb", "a\u200bb", "x" * 257]
)
def test_search_term_rejects(raw: str) -> None:
    with pytest.raises(GraphError) as ei:
        search_term(raw)
    assert ei.value.code == "invalid_input"
