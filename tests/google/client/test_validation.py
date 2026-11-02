from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from hoot.google import validation as v
from hoot.graph.errors import GraphError


@pytest.mark.parametrize("value", ["0123abcd", "f000000000000001", "a" * 32])
def test_message_id_ok(value: str) -> None:
    assert v.message_id(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        "abc",
        "a" * 33,
        "ABCDEF12",
        "0123abcg",
        "0123abcd/",
        "../0123abcd",
        "0123abcd%2f",
        "0123abcd?x",
        "0123abcd\n",
        " 0123abcd",
        None,
        1234567890,
    ],
)
def test_message_id_rejects(value: object) -> None:
    with pytest.raises(GraphError) as e:
        v.message_id(value)
    assert e.value.code == "invalid_input"


@pytest.mark.parametrize("value", ["INBOX", "Label_12", "CATEGORY_SOCIAL", "a" * 64])
def test_label_id_ok(value: str) -> None:
    assert v.label_id(value) == value


@pytest.mark.parametrize("value", ["", "a" * 65, "Label-1", "INBOX/x", "Label 1", "..", "%41"])
def test_label_id_rejects(value: str) -> None:
    with pytest.raises(GraphError):
        v.label_id(value)


@pytest.mark.parametrize("value", ["abc123", "fakeevent1_20261102T010000Z", "a" * 1024])
def test_event_id_ok(value: str) -> None:
    assert v.event_id(value) == value


@pytest.mark.parametrize("value", ["", "a" * 1025, "ev-1", "ev/1", "ev.1", "ev%2F", "ev?x"])
def test_event_id_rejects(value: str) -> None:
    with pytest.raises(GraphError):
        v.event_id(value)


@pytest.mark.parametrize("value", ["FAKEpagetoken1", "a-b_c", "x" * 512])
def test_page_token_ok(value: str) -> None:
    assert v.page_token(value) == value


@pytest.mark.parametrize(
    "value",
    ["", "x" * 513, "https://gmail.googleapis.com/x", "a=b", "a&b", "a/b", "a b", "a+b", None],
)
def test_page_token_rejects(value: object) -> None:
    with pytest.raises(GraphError):
        v.page_token(value)


def test_gmail_query_allows_operators_rejects_quotes() -> None:
    assert v.gmail_query("  from:alice@example.com is:unread ") == (
        "from:alice@example.com is:unread"
    )
    for bad in ['a"b', "a\\b", "a\x00b", "", "x" * 257, None]:
        with pytest.raises(GraphError):
            v.gmail_query(bad)


def test_rfc3339_and_before_epoch() -> None:
    dt = datetime(2026, 11, 2, 9, 30, 15, 123, tzinfo=timezone(timedelta(hours=11)))
    assert v.rfc3339(dt) == "2026-11-02T09:30:15+11:00"
    assert v.before_epoch(datetime(1970, 1, 1, 0, 1, tzinfo=UTC)) == 60
    for bad in [datetime(2026, 1, 1), "2026-01-01", None]:
        with pytest.raises(GraphError):
            v.rfc3339(bad)
        with pytest.raises(GraphError):
            v.before_epoch(bad)
    with pytest.raises(GraphError):
        v.before_epoch(datetime(1960, 1, 1, tzinfo=UTC))
