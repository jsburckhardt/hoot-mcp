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
        {"search": "x", "is_read": False},
        {"search": "x", "orderby": "receivedDateTime desc"},
        {"search": "x", "received_before": T0},
        {"search": "x", "received_on_or_before": T0},
        {"received_on_or_before": datetime(2026, 1, 1)},
        {"received_before": T0, "received_on_or_before": T0},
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


def test_received_before_rendered_first_in_utc() -> None:
    from datetime import datetime, timedelta, timezone

    before = datetime(2026, 10, 20, 20, 0, tzinfo=timezone(timedelta(hours=11)))
    params = Query(received_before=before, is_read=False).to_params()
    assert params["$filter"] == "receivedDateTime lt 2026-10-20T09:00:00Z and isRead eq false"


def test_received_before_requires_aware_datetime() -> None:
    from datetime import datetime

    with pytest.raises(GraphError):
        Query(received_before=datetime(2026, 1, 1))


@pytest.mark.parametrize(
    "extra",
    [{"orderby": "receivedDateTime desc"}, {"is_read": True}, {"received_before": "aware"}],
)
def test_search_cannot_combine_with_filter_or_orderby(extra: dict[str, object]) -> None:
    from datetime import UTC, datetime

    if extra.get("received_before") == "aware":
        extra = {"received_before": datetime(2026, 1, 1, tzinfo=UTC)}
    with pytest.raises(GraphError):
        Query(search="hello", **extra)  # type: ignore[arg-type]


def test_received_on_or_before_full_precision_and_leads_filter() -> None:
    ts = datetime(2026, 10, 22, 6, 0, 0, 123456, tzinfo=UTC)
    params = Query(received_on_or_before=ts, is_read=False).to_params()
    assert params["$filter"] == (
        "receivedDateTime le 2026-10-22T06:00:00.123456Z and isRead eq false"
    )


def test_received_before_keeps_microseconds() -> None:
    ts = datetime(2026, 10, 22, 17, 0, 0, 5, tzinfo=timedelta_tz(11))
    assert Query(received_before=ts).to_params()["$filter"] == (
        "receivedDateTime lt 2026-10-22T06:00:00.000005Z"
    )


def timedelta_tz(hours: int) -> Any:
    from datetime import timezone

    return timezone(timedelta(hours=hours))
