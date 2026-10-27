from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from hoot.graph import GraphError, search_term, validate_id, validate_range


@pytest.mark.parametrize(
    ("raw", "encoded"),
    [
        ("AAMkAD=", "AAMkAD%3D"),
        ("a+b/c_d-e", "a%2Bb%2Fc_d-e"),
        ("x" * 512, "x" * 512),
        # synthetic, real-shaped Outlook id (base64 with + / and padding); never a fixture
        ("AAMkAD" + "Zm9v+YmFy/" * 14 + "AAA=", "AAMkAD" + "Zm9v%2BYmFy%2F" * 14 + "AAA%3D"),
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
    assert search_term("from:alice AND subject:q3") == "from:alice AND subject:q3"  # KQL ok
    assert search_term("cafe\u0301") == "caf\u00e9"  # NFC


@pytest.mark.parametrize(
    "raw", ["", "   ", 'a"b', "a\x00b", "a\nb", "a\u202eb", "a\u200bb", "x" * 257, "a\\b", "\\"]
)
def test_search_term_rejects(raw: str) -> None:
    with pytest.raises(GraphError) as ei:
        search_term(raw)
    assert ei.value.code == "invalid_input"


T0 = datetime(2026, 3, 1, tzinfo=UTC)


def test_validate_range_ok() -> None:
    assert validate_range(T0, T0 + timedelta(days=366)) == (T0, T0 + timedelta(days=366))
    other = datetime(2026, 3, 1, 12, tzinfo=timezone(timedelta(hours=11)))
    validate_range(T0 - timedelta(hours=1), other)  # mixed offsets compare correctly


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (T0, T0),
        (T0 + timedelta(seconds=1), T0),
        (T0, T0 + timedelta(days=366, seconds=1)),
        (datetime(2026, 3, 1), datetime(2026, 3, 2)),
        (T0, datetime(2026, 3, 2)),
        ("2026-03-01", T0),
    ],
)
def test_validate_range_rejects(start: object, end: object) -> None:
    with pytest.raises(GraphError) as ei:
        validate_range(start, end)  # type: ignore[arg-type]
    assert ei.value.code == "invalid_input"
