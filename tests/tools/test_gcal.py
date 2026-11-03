"""Google Calendar read tools against the frozen GoogleClient interface."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from hoot.config import PROVIDER_GOOGLE, Config, parse_calendars
from hoot.tools.base import ToolSpec
from hoot.tools.gcal import gcal_tools

from .fakes import FakeGoogleClient, google_deps

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "google" / "calendar"
SYD = Config(provider=PROVIDER_GOOGLE, timezone="Australia/Sydney", account="gmail")
RANGE = {"start": "2026-02-09T00:00:00", "end": "2026-02-16T00:00:00"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def tools(client: FakeGoogleClient, config: Config = SYD) -> dict[str, ToolSpec[Any, Any]]:
    return {t.name: t for t in gcal_tools(google_deps(client, config))}


async def call(client: FakeGoogleClient, name: str, **args: Any) -> Any:
    spec = tools(client)[name]
    return await spec.handler(spec.input_model.model_validate(args))


def inner(value: str | None) -> str:
    assert value is not None
    return value.split(">>", 1)[1].rsplit("<</", 1)[0]


@pytest.mark.anyio
async def test_list_events_mapping_and_parameters() -> None:
    client = FakeGoogleClient(events=load("events_page.json")["items"])
    out = await call(client, "list_events", **RANGE, limit=10)
    name, kwargs = client.calls[0]
    assert name == "list_events"
    tz = kwargs["time_min"].tzinfo
    assert kwargs["time_min"] == datetime(2026, 2, 9, tzinfo=tz)
    assert kwargs["time_max"] - kwargs["time_min"] == timedelta(days=7)
    assert kwargs["time_min"].utcoffset() == timedelta(hours=11)  # naive -> HOOT_TIMEZONE
    assert (kwargs["time_zone"], kwargs["q"], kwargs["max_pages"]) == ("Australia/Sydney", None, 1)
    assert kwargs["max_results"] == 10
    single, occurrence, allday = out.events
    assert single.id == "fakeevent1" and single.type == "singleInstance"
    assert single.start.date_time == "2026-02-10T21:00:00"  # 10:00Z in Sydney (AEDT)
    assert single.start.time_zone == "Australia/Sydney"
    assert single.show_as == "busy" and single.is_cancelled is False and single.is_all_day is False
    assert single.series_master_id is None
    assert occurrence.type == "occurrence" and occurrence.series_master_id == "fakeevent3"
    assert occurrence.show_as == "free"
    assert allday.is_all_day is True and allday.is_cancelled is True
    assert allday.start.date_time == "2026-02-13T00:00:00"
    f = out.content.fields
    assert inner(f["0.subject"]) == "Subject 2"
    assert inner(f["0.location"]) == "Location 1"
    assert inner(f["0.body_preview"]) == "Lorem ipsum dolor sit amet 1."  # HTML stripped
    assert inner(f["0.organizer_name"]) == "Person 1"
    assert inner(f["0.organizer_email"]) == "user1@example.com"
    assert out.truncated is False


@pytest.mark.anyio
async def test_list_events_truncation_and_bad_ids_dropped() -> None:
    items = load("events_page.json")["items"]
    bad = {**items[0], "id": "bad id/.."}
    client = FakeGoogleClient(events=[bad, *items], events_truncated=False)
    out = await call(client, "list_events", **RANGE, limit=2)
    assert [e.id for e in out.events] == ["fakeevent1"]  # limit applied before dropping
    assert out.truncated is True
    client = FakeGoogleClient(events=items, events_truncated=True)
    assert (await call(client, "list_events", **RANGE)).truncated is True


@pytest.mark.anyio
@pytest.mark.parametrize(
    "rng",
    [
        {"start": "2026-02-16T00:00:00", "end": "2026-02-09T00:00:00"},
        {"start": "2026-01-01T00:00:00", "end": "2027-02-01T00:00:00"},
        {"start": "2026-10-04T02:30:00", "end": "2026-10-05T00:00:00"},  # DST gap
    ],
)
async def test_bad_ranges_rejected_before_any_call(rng: dict[str, str]) -> None:
    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "list_events", **rng)
    assert client.calls == []


@pytest.mark.anyio
async def test_search_events_server_side_query() -> None:
    items = load("events_page.json")["items"]
    client = FakeGoogleClient(events=items, events_truncated=True)
    out = await call(client, "search_events", **RANGE, query="sync", limit=1)
    kwargs = client.calls[0][1]
    assert kwargs["q"] == "sync" and kwargs["max_results"] == 100 and kwargs["max_pages"] == 1
    assert out.scanned == 3 and out.scan_capped is True
    assert out.scanned_until == "2026-02-13T00:00:00"  # last scanned: all-day start
    assert out.truncated is True and len(out.events) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ['a "quoted" term', "ctl\x00x"])
async def test_search_events_bad_term(bad: str) -> None:
    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "search_events", **RANGE, query=bad)
    assert client.calls == []


@pytest.mark.anyio
async def test_get_event_detail_mapping() -> None:
    client = FakeGoogleClient(events=[load("event_detail.json")])
    out = await call(client, "get_event", id="fakeevent1")
    assert client.calls[0] == (
        "get_event",
        {"event_id": "fakeevent1", "time_zone": "Australia/Sydney", "calendar_id": "primary"},
    )
    assert out.id == "fakeevent1" and out.calendar == "primary"
    assert [(a.type, a.response) for a in out.attendees] == [
        ("required", "accepted"),
        ("optional", "tentative"),
        ("required", "needsAction"),
    ]
    f = out.content.fields
    assert inner(f["join_url"]) == "https://example.com/meet/1"
    assert inner(f["body"]) == "Lorem ipsum dolor sit amet 1."
    assert inner(f["attendees.1.name"]) == "Person 2"
    assert inner(f["attendees.2.email"]) == "user3@example.com"


@pytest.mark.anyio
async def test_get_event_join_url_from_conference_entry_point() -> None:
    event = load("event_detail.json")
    del event["hangoutLink"]
    event["conferenceData"]["entryPoints"].reverse()  # phone first, video second
    out = await call(FakeGoogleClient(events=[event]), "get_event", id="fakeevent1")
    assert inner(out.content.fields["join_url"]) == "https://example.com/meet/1"


@pytest.mark.anyio
async def test_get_event_injection_is_enveloped_and_html_stripped() -> None:
    event = load("event_injection.json")
    out = await call(FakeGoogleClient(events=[event]), "get_event", id=event["id"])
    body = inner(out.content.fields["body"])
    assert "<script>" not in body and "alert(1)" not in body
    subject = out.content.fields["subject"]
    assert subject.count("<</untrusted:") == 1


@pytest.mark.anyio
@pytest.mark.parametrize("bad", ["bad-id", "../x", "a b", "a.b"])
async def test_get_event_invalid_id_before_any_call(bad: str) -> None:
    client = FakeGoogleClient()
    with pytest.raises(ToolError, match="Invalid input"):
        await call(client, "get_event", id=bad)
    assert client.calls == []


@pytest.mark.anyio
async def test_not_found_and_auth_errors() -> None:
    with pytest.raises(ToolError, match="not found"):
        await call(FakeGoogleClient(), "get_event", id="fakeevent1")
    client = FakeGoogleClient(errors={"list_events": "auth_required"})
    with pytest.raises(ToolError, match="hoot login --account gmail"):
        await call(client, "list_events", **RANGE)


@pytest.mark.anyio
async def test_aware_input_times_pass_through() -> None:
    client = FakeGoogleClient()
    start = datetime(2026, 2, 9, tzinfo=UTC)
    await call(client, "list_events", start=start, end=start + timedelta(days=1))
    assert client.calls[0][1]["time_min"] == start


def test_raw_description_truncated_before_html_to_text(monkeypatch: pytest.MonkeyPatch) -> None:
    import hoot.tools.gcal as gcal

    seen: list[int] = []

    def spy(text: str) -> str:
        seen.append(len(text))
        return "x"

    monkeypatch.setattr(gcal, "html_to_text", spy)
    huge = "<p>" + "a" * (gcal.MAX_RAW_DESCRIPTION * 3)
    assert gcal._text(huge) == "x"
    assert seen == [gcal.MAX_RAW_DESCRIPTION]
    plain = "b" * (gcal.MAX_RAW_DESCRIPTION + 10)
    assert gcal._text(plain) == "b" * gcal.MAX_RAW_DESCRIPTION


# --- multiple calendars (#55) -------------------------------------------------

FAMILY = "fakefamily0000000001@group.calendar.google.com"
HOLIDAYS = "en.australian#holiday@group.v.calendar.google.com"
MULTI = Config(
    provider=PROVIDER_GOOGLE,
    timezone="UTC",
    account="gmail",
    google_calendars=parse_calendars(f"primary,family={FAMILY},holidays={HOLIDAYS}"),
)


def ev(eid: str, start: str, summary: str = "Subject 1") -> dict[str, Any]:
    return {
        "id": eid,
        "summary": summary,
        "start": {"dateTime": start},
        "end": {"dateTime": start},
    }


async def mcall(client: FakeGoogleClient, name: str, **args: Any) -> Any:
    spec = tools(client, MULTI)[name]
    return await spec.handler(spec.input_model.model_validate(args))


@pytest.mark.anyio
async def test_list_events_merges_all_calendars_sorted_with_labels() -> None:
    client = FakeGoogleClient(
        calendars={
            "primary": (
                [ev("p1", "2026-02-10T09:00:00Z"), ev("p2", "2026-02-12T09:00:00Z")],
                False,
            ),
            FAMILY: ([ev("f1", "2026-02-11T09:00:00Z")], False),
            HOLIDAYS: ([{"id": "h1", "start": {"date": "2026-02-09"}, "end": {}}], False),
        }
    )
    out = await mcall(client, "list_events", **RANGE)
    assert [(e.id, e.calendar) for e in out.events] == [
        ("h1", "holidays"),
        ("p1", "primary"),
        ("f1", "family"),
        ("p2", "primary"),
    ]
    assert [e.index for e in out.events] == [0, 1, 2, 3]
    assert out.truncated is False and out.calendar_errors == []
    assert [kw["calendar_id"] for _, kw in client.calls] == ["primary", FAMILY, HOLIDAYS]
    assert inner(out.content.fields["1.subject"]) == "Subject 1"


@pytest.mark.anyio
async def test_list_events_overall_limit_and_truncation() -> None:
    client = FakeGoogleClient(
        calendars={
            "primary": (
                [ev("p1", "2026-02-10T09:00:00Z"), ev("p2", "2026-02-12T09:00:00Z")],
                False,
            ),
            FAMILY: ([ev("f1", "2026-02-11T09:00:00Z")], False),
            HOLIDAYS: ([], False),
        }
    )
    out = await mcall(client, "list_events", **RANGE, limit=2)
    assert [e.id for e in out.events] == ["p1", "f1"]
    assert out.truncated is True
    assert {kw["max_results"] for _, kw in client.calls} == {2}  # per-calendar cap
    client = FakeGoogleClient(
        calendars={"primary": ([], False), FAMILY: ([], True), HOLIDAYS: ([], False)}
    )
    assert (await mcall(client, "list_events", **RANGE)).truncated is True


@pytest.mark.anyio
async def test_calendar_input_restricts_by_alias_or_id() -> None:
    client = FakeGoogleClient(calendars={FAMILY: ([ev("f1", "2026-02-11T09:00:00Z")], False)})
    out = await mcall(client, "list_events", **RANGE, calendar="family")
    assert [e.calendar for e in out.events] == ["family"]
    out = await mcall(client, "list_events", **RANGE, calendar=FAMILY)
    assert [e.calendar for e in out.events] == ["family"]
    assert [kw["calendar_id"] for _, kw in client.calls] == [FAMILY, FAMILY]


@pytest.mark.anyio
@pytest.mark.parametrize("name", ["other", "FAMILY", "fakeother@group.calendar.google.com"])
async def test_unknown_calendar_rejected_without_echo(name: str) -> None:
    client = FakeGoogleClient()
    for tool, extra in (
        ("list_events", RANGE),
        ("search_events", {**RANGE, "query": "x"}),
        ("get_event", {"id": "fakeevent1"}),
    ):
        with pytest.raises(ToolError, match="Unknown calendar") as e:
            await mcall(client, tool, **extra, calendar=name)
        assert name not in str(e.value)
    assert client.calls == []


@pytest.mark.anyio
async def test_per_calendar_errors_reported_not_fatal() -> None:
    client = FakeGoogleClient(
        calendars={"primary": ([ev("p1", "2026-02-10T09:00:00Z")], False)},
        errors={f"list_events:{FAMILY}": "not_found", f"list_events:{HOLIDAYS}": "forbidden"},
    )
    out = await mcall(client, "list_events", **RANGE)
    assert [e.id for e in out.events] == ["p1"]
    assert [(c.calendar, c.error) for c in out.calendar_errors] == [
        ("family", "not_found"),
        ("holidays", "forbidden"),
    ]
    out = await mcall(client, "search_events", **RANGE, query="x")
    assert len(out.calendar_errors) == 2


@pytest.mark.anyio
async def test_all_calendars_failing_or_hard_error_fails_the_call() -> None:
    client = FakeGoogleClient(errors={"list_events": "not_found"})
    with pytest.raises(ToolError, match="not found"):
        await mcall(client, "list_events", **RANGE)
    client = FakeGoogleClient(errors={f"list_events:{FAMILY}": "throttled"})
    with pytest.raises(ToolError, match=r"(?i)throttl|rate|too many"):
        await mcall(client, "list_events", **RANGE)


@pytest.mark.anyio
async def test_search_events_capped_calendar_cuts_merge_at_scanned_until() -> None:
    capped = [ev(f"f{i}", f"2026-02-10T{i:02d}:00:00Z") for i in range(3)]
    client = FakeGoogleClient(
        calendars={
            "primary": (
                [ev("p1", "2026-02-10T01:30:00Z"), ev("p2", "2026-02-12T00:00:00Z")],
                False,
            ),
            FAMILY: (capped, True),
            HOLIDAYS: ([], False),
        }
    )
    out = await mcall(client, "search_events", **RANGE, query="x")
    assert [e.id for e in out.events] == ["f0", "f1", "p1", "f2"]  # p2 is after the cut
    assert out.scanned == 5 and out.scan_capped is True
    assert out.scanned_until == "2026-02-10T02:00:00"
    assert {kw["q"] for _, kw in client.calls} == {"x"}
    assert out.truncated is False


@pytest.mark.anyio
async def test_get_event_calendar_choice() -> None:
    client = FakeGoogleClient(calendars={HOLIDAYS: ([ev("h1", "2026-02-10T00:00:00Z")], False)})
    out = await mcall(client, "get_event", id="h1", calendar="holidays")
    assert out.calendar == "holidays" and client.calls[-1][1]["calendar_id"] == HOLIDAYS
    cfg = Config(
        provider=PROVIDER_GOOGLE,
        account="gmail",
        google_calendars=parse_calendars(f"family={FAMILY},{HOLIDAYS}"),
    )
    spec = tools(client, cfg)["get_event"]
    out = await spec.handler(spec.input_model.model_validate({"id": "h1", "calendar": HOLIDAYS}))
    assert out.calendar == HOLIDAYS  # no alias: label is the id
    with pytest.raises(ToolError, match="not found"):  # default: first configured (family)
        await spec.handler(spec.input_model.model_validate({"id": "h1"}))
    assert client.calls[-1][1]["calendar_id"] == FAMILY


def test_descriptions_list_configured_labels() -> None:
    specs = tools(FakeGoogleClient(), MULTI)
    assert "primary, family, holidays" in specs["list_events"].description
    assert "primary, family, holidays" in specs["search_events"].description


@pytest.mark.anyio
async def test_search_capped_unparseable_last_start_uses_last_parseable() -> None:
    capped = [ev("f0", "2026-02-10T01:00:00Z"), ev("f1", "2026-02-10T02:00:00Z"), ev("fx", "bad")]
    client = FakeGoogleClient(
        calendars={
            "primary": ([ev("p1", "2026-02-10T03:00:00Z")], False),
            FAMILY: (capped, True),
            HOLIDAYS: ([], False),
        }
    )
    out = await mcall(client, "search_events", **RANGE, query="x")
    assert out.scan_capped is True and out.scanned == 4
    assert out.scanned_until == "2026-02-10T02:00:00"
    assert [e.id for e in out.events] == ["f0", "f1"]  # p1 after the cut


@pytest.mark.anyio
async def test_search_capped_without_any_parseable_start_flags_null_until() -> None:
    client = FakeGoogleClient(
        calendars={
            "primary": ([ev("p1", "2026-02-10T03:00:00Z")], False),
            FAMILY: ([ev("fx", "bad")], True),
            HOLIDAYS: ([], False),
        }
    )
    out = await mcall(client, "search_events", **RANGE, query="x")
    assert out.scan_capped is True and out.scanned_until is None
    assert [e.id for e in out.events] == ["p1", "fx"]


@pytest.mark.anyio
async def test_events_in_several_calendars_deduped_first_configured_wins() -> None:
    shared_p = {**ev("pcopy", "2026-02-10T09:00:00Z"), "iCalUID": "uid1@example.com"}
    shared_f = {**ev("fcopy", "2026-02-10T09:00:00Z"), "iCalUID": "uid1@example.com"}
    # same series (iCalUID), other occurrence: kept
    other_occ = {**ev("focc", "2026-02-11T09:00:00Z"), "iCalUID": "uid1@example.com"}
    client = FakeGoogleClient(
        calendars={
            "primary": ([shared_p], False),
            FAMILY: ([shared_f, other_occ], False),
            HOLIDAYS: ([ev("pcopy", "2026-02-10T09:00:00Z")], False),  # no uid: by id
        }
    )
    for name, extra in (("list_events", {}), ("search_events", {"query": "x"})):
        out = await mcall(client, name, **RANGE, **extra)
        assert [(e.id, e.calendar) for e in out.events] == [
            ("pcopy", "primary"),
            ("focc", "family"),
        ]
