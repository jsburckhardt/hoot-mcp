from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from hoot.graph import GraphError, Query

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def test_empty_query_has_no_params() -> None:
    assert Query().to_params() == {}


def test_is_read_true() -> None:
    assert Query(is_read=True).to_params() == {"$filter": "isRead eq true"}


def test_search_normalised_and_quoted() -> None:
    assert Query(search="  cafe\u0301 ").to_params() == {"$search": '"caf\u00e9"'}


def test_frozen() -> None:
    q = Query(top=1)
    with pytest.raises(AttributeError):
        q.top = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"top": 0},
        {"top": 101},
        {"top": True},
        {"top": "5"},
        {"select": ["subject"]},
        {"select": ("subject,from",)},
        {"select": ("a b",)},
        {"select": ("x" * 65,)},
        {"select": ("$filter=x",)},
        {"select": ("ok",) * 33},
        {"orderby": "x desc,y"},
        {"orderby": "x sideways"},
        {"orderby": "x;y"},
        {"search": 'a"b'},
        {"search": "a\\b"},
        {"start": T0},
        {"end": T0},
        {"start": T0, "end": T0},
        {"start": datetime(2026, 1, 1), "end": datetime(2026, 1, 2)},
        {"is_read": "true"},
    ],
)
def test_query_rejects(kwargs: dict[str, Any]) -> None:
    with pytest.raises(GraphError) as ei:
        Query(**kwargs)
    assert ei.value.code == "invalid_input"


def test_from_mapping_ok() -> None:
    assert Query.from_mapping({"top": 5, "select": ("id",)}) == Query(top=5, select=("id",))


@pytest.mark.parametrize("data", [{"$filter": "x"}, {"filter": "x"}, {"top": 1, "skip": 2}, []])
def test_from_mapping_rejects_unknown(data: Any) -> None:
    with pytest.raises(GraphError) as ei:
        Query.from_mapping(data)
    assert ei.value.code == "invalid_input"


def test_range_rendered() -> None:
    q = Query(start=T0, end=T0 + timedelta(days=366))
    assert q.to_params()["endDateTime"] == "2027-01-02T00:00:00+00:00"
