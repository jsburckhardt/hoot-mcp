"""Fixture scrubber (scripts/record_fixture.py) tests and the fixture guard (CC-fixtures)."""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import random
import re
import string
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "record_fixture", ROOT / "scripts" / "record_fixture.py"
)
assert _spec and _spec.loader
rf = importlib.util.module_from_spec(_spec)
sys.modules["record_fixture"] = rf  # dataclasses need the module registered
_spec.loader.exec_module(rf)

FIXTURES = ROOT / "tests" / "fixtures"


def dumps(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False)


# --- fixture guard over every committed fixture and fake ------------------------------


def _fixture_files() -> list[Path]:
    """Every text file under tests/fixtures (binary files are skipped)."""
    out = []
    for p in sorted(FIXTURES.rglob("*")):
        if p.is_file() and b"\x00" not in p.read_bytes()[:8192]:
            out.append(p)
    return out


def _fakes_files() -> list[Path]:
    return sorted((ROOT / "tests").rglob("fakes.py"))


def _literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def test_fixture_tree_is_not_empty() -> None:
    assert len([p for p in _fixture_files() if p.suffix == ".json"]) >= 12
    assert len(_fakes_files()) >= 2


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.relative_to(FIXTURES).as_posix())
def test_fixture_guard(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    deny = rf.load_denylist()
    if path.suffix == ".json":
        findings = rf.find_personal_data(json.loads(text), deny)
    else:
        findings = rf.find_personal_data_text(text, deny)
    assert not findings, f"{path.name}: personal-data findings {sorted(set(findings))}"


@pytest.mark.parametrize("path", _fakes_files(), ids=lambda p: p.relative_to(ROOT).as_posix())
def test_fakes_guard(path: Path) -> None:
    deny = rf.load_denylist()
    findings = [f for lit in _literals(path) for f in rf.find_personal_data_text(lit, deny)]
    assert not findings, f"{path.name}: personal-data findings {sorted(set(findings))}"


def test_guard_scans_non_json_fixture_text() -> None:
    assert "email" in rf.find_personal_data_text("From: bob@gmail.com\r\n")


def test_fakes_literal_scan_catches_leaks(tmp_path: Path) -> None:
    src = tmp_path / "fakes.py"
    src.write_text(
        'X = "AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAAD"\nY = f"{X} bob@gmail.com"\n'
    )
    found = [f for lit in _literals(src) for f in rf.find_personal_data_text(lit)]
    assert {"real-outlook-id", "email"} <= set(found)


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("someone@gmail.com", "email"),
        ("a.b@hotmail.com", "email"),
        ("visit outlook.com today", "consumer-domain"),
        ("users('x%40live.com.au')", "email"),
        ("call +61 412 345 678", "phone"),
        ("(02) 9876 5432", "phone"),
        ("0412 345 678", "phone"),
        ("https://evil.example.io/x", "url-host"),
        ("https://outlook.live.com/owa/?ItemID=1", "url-host"),
        ("AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAAD", "real-outlook-id"),
        ("ZlnW4RIAV06KYYwlrfNZvQAAKGWwbw1==", "id-shape"),
        ("AAMkAGI2TG93AAAseriesMaster=", "id-shape"),
        ("x/" + "Qm9iIFNtaXRoIGxpdmVzIGF0IDEyIFNlY3JldCBTdHJlZXQ" + "/y", "base64"),
        ("bøb@exämple.de", "email"),
        ("bob@EXAMPLE.com.evil.io", "email"),
        ("bob@xn--exmple-cua.com", "email"),
        ("bob@\uff47\uff4d\uff41\uff49\uff4c\uff0e\uff43\uff4f\uff4d", "email"),
        ("https://teams.microsoft.com/l/x@thread.v2/bob@gmail.com", "email"),
        ("https://evil.io/l/meetup-join/19:m@thread.v2/0", "url-host"),
    ],
)
def test_guard_flags(value: str, kind: str) -> None:
    assert kind in rf.find_personal_data({"k": [value]})


@pytest.mark.parametrize(
    "value",
    [
        "user1@example.com",
        "billing@contoso.example.com",
        "alexw@contoso.com",
        "https://graph.microsoft.com/v1.0/me/messages?%24skip=2",
        "https://teams.microsoft.com/l/meetup-join/x",
        "2026-10-24T08:31:00",
        "2026-10-26T00:00:00+11:00",
        "6f0c3c58-2b7a-4c6e-9d0e-1a2b3c4d5e6f",
        "Invoice #1042",
        "AAMkAGI2TG93AAA1=",
        "FAKEId00000000000000000001=",
        "Prefer: outlook.timezone",
        "bob@EXAMPLE.COM",
        "bob@Example.Net",
        "bob@example.com.",
        "https://example.net/x",
        "https://teams.microsoft.com/l/meetup-join/19%3ameeting_FAKE1%40thread.v2/0",
        "https://teams.microsoft.com/l/chat/19:abc@thread.skype/0",
        "FAKEId0000000000000000000000000000000000000000000000001==",
        "reminderMinutesBeforeStart",
        "SECRET-ACCESS-TOKEN-7f3a",
        "00000000-0000-4000-8000-000000000001",
    ],
)
def test_guard_allows(value: str) -> None:
    assert rf.find_personal_data({"k": value}) == []


def test_guard_denylist_from_env_file(tmp_path: Path) -> None:
    deny = tmp_path / "deny.txt"
    deny.write_text("# comment\nZorblax\n\n", encoding="utf-8")
    terms = rf.load_denylist({rf.DENYLIST_ENV: str(deny)})
    assert terms == ["Zorblax"]
    assert rf.find_personal_data({"k": "hi zorBLAX"}, terms) == ["denylist"]
    assert rf.load_denylist({}) == []


def test_guard_scans_keys() -> None:
    assert "email" in rf.find_personal_data({"bob@gmail.com": 1})


# --- scrubber: policy ------------------------------------------------------------------

SAMPLE: dict[str, Any] = {
    "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#users('ann%40hotmail.com')"
    "/mailFolders('AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAAD')/messages(id,subject)",
    "value": [
        {
            "@odata.etag": 'W/"CQAAABYAAAD"',
            "id": "AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAADmsg1AAA=",
            "seriesMasterId": "AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAADmaster=",
            "subject": "Dinner with Ann",
            "bodyPreview": "Call me on +61 412 345 678",
            "body": {"contentType": "html", "content": "<html><p>hi Ann</p></html>"},
            "type": "occurrence",
            "showAs": "busy",
            "importance": "high",
            "isAllDay": False,
            "reminderMinutesBeforeStart": 15,
            "start": {"dateTime": "2026-10-28T09:30:00.0000000", "timeZone": "Australia/Sydney"},
            "end": {"dateTime": "2026-10-28T10:00:00.0000000", "timeZone": "Australia/Sydney"},
            "location": {"displayName": "12 Secret St", "locationType": "streetAddress"},
            "organizer": {"emailAddress": {"name": "Ann Smith", "address": "ann@hotmail.com"}},
            "attendees": [
                {
                    "type": "required",
                    "status": {"response": "accepted", "time": "0001-01-01T00:00:00Z"},
                    "emailAddress": {"name": "Ann Smith", "address": "ann@hotmail.com"},
                }
            ],
            "onlineMeeting": {"joinUrl": "https://teams.live.com/meet/9876543210"},
            "categories": ["Family"],
            "webLink": "https://outlook.live.com/owa/?ItemID=AQMk123",
        },
        {
            "id": "AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAADmsg2AAA=",
            "seriesMasterId": "AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAADmaster=",
            "subject": "Dinner with Ann",
            "type": "weirdEnumFromTheFuture",
            "start": {"dateTime": "2026-11-04T09:30:00.0000000", "timeZone": "Juan Time"},
        },
    ],
    "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/calendarView?"
    "startDateTime=2026-10-26T00%3A00%3A00%2B11%3A00&%24top=2&%24skiptoken=REALTOKEN123"
    "&%24search=%22ann%22",
}


def test_scrub_policy_sample() -> None:
    out = rf.scrub(SAMPLE)
    text = dumps(out)
    for secret in ("Ann", "hotmail", "Secret", "Family", "REALTOKEN", "AQMk", "412", "Juan"):
        assert secret not in text
    v0, v1 = out["value"]
    # keys, enums, booleans, numbers kept
    assert set(v0) == set(SAMPLE["value"][0])
    assert (v0["type"], v0["showAs"], v0["importance"]) == ("occurrence", "busy", "high")
    assert v0["body"]["contentType"] == "html" and v0["location"]["locationType"] == "streetAddress"
    assert v0["isAllDay"] is False and v0["reminderMinutesBeforeStart"] == 15
    assert v0["attendees"][0]["status"]["response"] == "accepted"
    assert v1["type"] != "weirdEnumFromTheFuture"
    # deterministic fakes, consistent within the payload
    assert v0["organizer"]["emailAddress"] == {"name": "Person 1", "address": "user1@example.com"}
    assert v0["attendees"][0]["emailAddress"] == v0["organizer"]["emailAddress"]
    assert v0["subject"] == v1["subject"] == "Subject 1"
    assert v0["seriesMasterId"] == v1["seriesMasterId"] and v0["id"] != v1["id"]
    assert v0["id"].startswith("FAKE") and len(v0["id"]) == len(SAMPLE["value"][0]["id"])
    assert v0["id"].endswith("=")
    assert v0["onlineMeeting"]["joinUrl"] == "https://example.com/meet/1"
    assert v0["webLink"].startswith("https://example.com/link/")
    assert v0["body"]["content"].startswith("<html>") and "Lorem ipsum" in v0["body"]["content"]
    assert v0["location"]["displayName"] == "Location 1"
    # timezones: every value becomes the neutral UTC (the owner's tz is location data)
    assert v0["start"]["timeZone"] == "UTC" and v1["start"]["timeZone"] == "UTC"
    # timestamps shifted by a whole number of weeks and floored to the hour; sentinel kept
    assert v0["start"]["dateTime"] == "2026-01-07T09:00:00.0000000"
    assert v1["start"]["dateTime"] == "2026-01-14T09:00:00.0000000"
    assert v0["attendees"][0]["status"]["time"] == "0001-01-01T00:00:00Z"
    # nextLink: host/path kept, token faked, timestamps shifted, free text dropped
    nl = out["@odata.nextLink"]
    assert nl.startswith("https://graph.microsoft.com/v1.0/me/calendarView?")
    assert "%24skiptoken=FAKEskiptoken1" in nl and "%24top=2" in nl
    assert "startDateTime=2026-01-05T00%3A00%3A00%2B11%3A00" in nl
    assert "%24search=FAKE" in nl
    ctx = out["@odata.context"]
    assert ctx.startswith("https://graph.microsoft.com/v1.0/$metadata#users('user1%40example.com')")
    assert ctx.endswith("/messages(id,subject)")
    assert out["value"][0]["@odata.etag"] == 'W/"FAKEetag1"'
    assert rf.find_personal_data(out) == []


def test_scrub_is_deterministic_and_idempotent() -> None:
    once = rf.scrub(SAMPLE)
    assert rf.scrub(json.loads(dumps(SAMPLE))) == once
    assert rf.scrub(once) == once


def test_scrub_does_not_mutate_input() -> None:
    before = dumps(SAMPLE)
    rf.scrub(SAMPLE)
    assert dumps(SAMPLE) == before


def test_well_known_folder_names_kept() -> None:
    out = rf.scrub({"value": [{"displayName": "Inbox"}, {"displayName": "Juan's stuff"}]})
    assert out["value"][0]["displayName"] == "Inbox"
    assert out["value"][1]["displayName"] == "Name 1"


def test_fake_numbers_do_not_collide_with_existing_fakes() -> None:
    out = rf.scrub({"a": {"address": "user1@example.com"}, "b": {"address": "x@gmail.com"}})
    assert out["b"]["address"] == "user2@example.com"


# --- scrubber: property test ------------------------------------------------------------

KEYS = [
    "subject", "bodyPreview", "content", "name", "address", "displayName", "id", "parentFolderId",
    "joinUrl", "webLink", "type", "showAs", "timeZone", "code", "message", "categories", "notes",
    "@odata.nextLink", "@odata.context", "@odata.etag", "x", "value",
]  # fmt: skip


def _rand_word(r: random.Random, n: int = 8) -> str:
    return "".join(r.choice(string.ascii_lowercase) for _ in range(n))


def _secret(r: random.Random) -> str:
    w = _rand_word(r)
    choices = [
        f"{w}@{r.choice(['gmail.com', 'hotmail.com', 'outlook.com', 'live.com.au', 'corp.io'])}",
        f"Zq{w.capitalize()} Xv{_rand_word(r).capitalize()}",
        f"https://{w}.zz/path/{_rand_word(r)}?q={w}",
        "AQMk" + "".join(r.choice(string.ascii_letters + string.digits) for _ in range(60)) + "=",
        f"+61 4{r.randint(10, 99)} {r.randint(100, 999)} {r.randint(100, 999)}",
        f"secret-{w}",
    ]
    return r.choice(choices)


def _embed(r: random.Random, secret: str) -> str:
    return r.choice([secret, f"hello {secret} bye", f"<p>{secret}</p>", f"{secret}\r\n{secret}"])


def _tree(r: random.Random, secrets: list[str], depth: int = 0) -> Any:
    kind = r.random()
    if depth > 3 or kind < 0.35:
        s = _secret(r)
        secrets.append(s)
        return _embed(r, s)
    if kind < 0.45:
        return r.choice([True, False, None, r.randint(0, 999), 1.5])
    if kind < 0.7:
        return [_tree(r, secrets, depth + 1) for _ in range(r.randint(0, 4))]
    return {r.choice(KEYS): _tree(r, secrets, depth + 1) for _ in range(r.randint(1, 5))}


def _shape(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: _shape(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_shape(v) for v in x]
    return type(x).__name__


@pytest.mark.parametrize("seed", range(200))
def test_property_personal_strings_never_survive(seed: int) -> None:
    r = random.Random(seed)  # noqa: S311 - deterministic test data, not crypto
    secrets: list[str] = []
    payload = {"value": [_tree(r, secrets) for _ in range(3)]}
    out = rf.scrub(payload)
    text = dumps(out)
    for s in secrets:
        assert s not in text
        for part in re.split(r"[^A-Za-z0-9]+", s):
            if len(part) >= 6:
                assert part not in text, (seed, part)
    assert _shape(out) == _shape(payload)  # keys and structure intact
    assert rf.find_personal_data(out) == []
    assert rf.scrub(out) == out
    assert rf.scrub(payload) == out


# --- scrubber: review round 1 -----------------------------------------------------------


def test_numbers_zeroed_unless_allowlisted() -> None:
    payload = {
        "coordinates": {"latitude": -33.8688, "longitude": 151.2093, "altitude": 58.0},
        "accuracy": 12, "businessPhones": [61412345678], "mobilePhone": 412345678,
        "postalCode": 2000, "unreadItemCount": 3, "size": 2048, "sequence": 4,
        "reminderMinutesBeforeStart": 15, "mysteryNumber": 42, "ratio": 0.5,
        "isRead": True,
    }  # fmt: skip
    out = rf.scrub(payload)
    assert out["coordinates"] == {"latitude": 0.0, "longitude": 0.0, "altitude": 0.0}
    assert (out["accuracy"], out["businessPhones"], out["mobilePhone"], out["postalCode"]) == (
        0, [0], 0, 0,
    )  # fmt: skip
    assert (out["unreadItemCount"], out["size"], out["sequence"]) == (3, 2048, 4)
    assert out["reminderMinutesBeforeStart"] == 15
    assert out["mysteryNumber"] == 0 and out["ratio"] == 0.0 and out["isRead"] is True
    assert rf.find_personal_data(out) == []


@pytest.mark.parametrize(
    ("payload", "kind"),
    [
        ({"latitude": -33.8}, "lat-lon"),
        ({"x": [{"lng": 151.2}]}, "lat-lon"),
        ({"unreadItemCount": 61412345678}, "long-number"),
        ({"v": [-12345678]}, "long-number"),
    ],
)
def test_guard_flags_numbers(payload: Any, kind: str) -> None:
    assert kind in rf.find_personal_data(payload)


def test_guard_allows_safe_numbers() -> None:
    assert rf.find_personal_data({"latitude": 0, "totalItemCount": 1234567, "x": 1.5}) == []


def test_keys_outside_rule_are_renamed() -> None:
    payload = {
        "String {66f5a359-4659-4830-9070-00047ec6ac6e} Name Ann Smith": "x",
        "ann_smith": "y", "AnnSmith": 1, "a" * 41: True, "request-id": "z",
        "subject": "s", "@odata.etag": 'W/"x"', "displayName": "d",
    }  # fmt: skip
    out = rf.scrub(payload)
    keys = list(out)
    assert keys[:4] == ["key1", "key2", "key3", "key4"]
    assert keys[4:] == ["request-id", "subject", "@odata.etag", "displayName"]
    assert rf.scrub(out) == out
    again = rf.scrub({"value": [{"Ann Smith": 1}, {"Ann Smith": 2}]})
    assert [list(v) for v in again["value"]] == [["key1"], ["key1"]]
    assert rf.find_personal_data(out) == []


@pytest.mark.parametrize("key", ["Ann Smith", "ann_smith", "AnnSmith", "a" * 41, "x-y", "é"])
def test_guard_flags_bad_keys(key: str) -> None:
    assert "key" in rf.find_personal_data({key: 1})


def test_odata_context_tokens_redacted() -> None:
    ctx = (
        "https://graph.microsoft.com/v1.0/$metadata#users('ann%40hotmail.com')"
        "/mailFolders('inbox')/messages(id,subject,AnnSecretProp)/$entity"
    )
    out = rf.scrub({"@odata.context": ctx})["@odata.context"]
    assert out.endswith(
        "#users('user1%40example.com')/mailFolders('inbox')/messages(id,subject,redacted)/$entity"
    )
    coll = rf.scrub(
        {
            "@odata.context": "https://graph.microsoft.com/v1.0/$metadata"
            "#Collection(microsoft.graph.event) secret words"
        }
    )["@odata.context"]
    assert coll.endswith("#Collection(microsoft.graph.event)redacted")
    assert "secret" not in coll and "Ann" not in out


@pytest.mark.parametrize(
    "tz", ["Australia/Sydney", "AUS Eastern Standard Time", "Juan Time", "UTC"]
)
def test_timezones_become_neutral(tz: str) -> None:
    out = rf.scrub({"start": {"timeZone": tz}, "originalStartTimeZone": tz})
    assert out == {"start": {"timeZone": "UTC"}, "originalStartTimeZone": "UTC"}
    assert rf.scrub({"timeZone": "Etc/UTC"}) == {"timeZone": "Etc/UTC"}


def test_timestamps_rounded_and_outliers_clamped() -> None:
    payload = {
        "a": "2026-10-28T09:47:13.1234567",
        "b": "2026-10-29T23:59:59Z",
        "c": "2026-10-30",
        "birthday": "1984-03-02T00:00:00Z",  # > 2 years from the median -> median
        "far": "2031-01-01T05:05:00+11:00",
        "sentinel": "0001-01-01T00:00:00Z",
    }
    out = rf.scrub(payload)
    assert out["a"] == "2026-01-07T09:00:00.0000000"
    assert out["b"] == "2026-01-08T23:00:00Z"
    assert out["c"] == "2026-01-09"
    assert out["birthday"] == "2026-01-08T00:00:00Z"  # median date, own time rounded
    assert out["far"] == "2026-01-08T05:00:00+11:00"
    assert out["sentinel"] == "0001-01-01T00:00:00Z"
    assert "1984" not in dumps(out) and "2031" not in dumps(out)
    assert rf.scrub(out) == out


def test_error_codes_closed_set() -> None:
    out = rf.scrub(
        {"error": {"code": "ErrorItemNotFound", "innerError": {"code": "ErrorAnnSmith"}}}
    )
    assert out["error"]["code"] == "ErrorItemNotFound"
    assert out["error"]["innerError"]["code"] == "Text 1"


@pytest.mark.parametrize(
    ("param", "value", "kept"),
    [
        ("$select", "id,subject,start/dateTime", True),
        ("$orderby", "receivedDateTime desc,subject asc", True),
        ("$expand", "attachments", True),
        ("$top", "25", True),
        ("$count", "true", True),
        ("$select", "id,Ann Smith", False),
        ("$orderby", "subject sideways", False),
        ("$expand", "attachments($filter=name eq 'ann')", False),
        ("$top", "ann", False),
        ("$select", "id," + "a" * 41, False),
    ],
)
def test_structural_query_values(param: str, value: str, kept: bool) -> None:
    url = "https://graph.microsoft.com/v1.0/me/messages?" + urlencode({param: value})
    out = rf.scrub({"@odata.nextLink": url})["@odata.nextLink"]
    got = dict(parse_qsl(urlsplit(out).query))[param]
    assert got == (value if kept else "FAKE")


def test_scrubbed_ids_are_fake_counters() -> None:
    out = rf.scrub({"id": "AAMk" + "Qm9i" * 30 + "=", "parentFolderId": "x" * 30})
    assert re.fullmatch(r"FAKEId0+1=", out["id"]) and re.fullmatch(
        r"FAKEId0+2", out["parentFolderId"]
    )
    assert rf.find_personal_data(out) == []


# --- CLI ----------------------------------------------------------------------------------


@pytest.fixture
def denylist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    deny = tmp_path / "deny.txt"
    deny.write_text("# owner terms\nZorblaxQuux\n", encoding="utf-8")
    monkeypatch.setenv(rf.DENYLIST_ENV, str(deny))
    return deny


def _run(monkeypatch: pytest.MonkeyPatch, text: str) -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    code: int = rf.main()
    return code


def test_cli_scrubs_stdin_to_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], denylist: Path
) -> None:
    assert _run(monkeypatch, dumps(SAMPLE)) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == rf.scrub(SAMPLE) and err == ""


def test_cli_rejects_bad_json_without_echo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], denylist: Path
) -> None:
    assert _run(monkeypatch, "{ann@hotmail.com") == 2
    out, err = capsys.readouterr()
    assert out == "" and "hotmail" not in err


def test_cli_refuses_when_guard_fires(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], denylist: Path
) -> None:
    denylist.write_text("Subject\n", encoding="utf-8")  # every scrubbed subject trips it
    assert _run(monkeypatch, dumps({"subject": "x"})) == 3
    out, err = capsys.readouterr()
    assert out == "" and "Subject" not in err


@pytest.mark.parametrize("setup", ["unset", "missing", "empty", "comments-only"])
def test_cli_requires_denylist(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, setup: str
) -> None:
    path = tmp_path / "deny.txt"
    if setup == "unset":
        monkeypatch.delenv(rf.DENYLIST_ENV, raising=False)
    else:
        monkeypatch.setenv(rf.DENYLIST_ENV, str(path))
    if setup == "empty":
        path.write_text("\n", encoding="utf-8")
    if setup == "comments-only":
        path.write_text("# nothing\n", encoding="utf-8")
    assert _run(monkeypatch, dumps({"subject": "ann@hotmail.com"})) == 4
    out, err = capsys.readouterr()
    assert out == "" and "hotmail" not in err and str(tmp_path) not in err


def test_cli_internal_error_is_generic(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], denylist: Path
) -> None:
    def boom(payload: Any) -> Any:
        raise RuntimeError(f"leak {payload}")

    monkeypatch.setattr(rf, "scrub", boom)
    assert _run(monkeypatch, dumps({"subject": "ann@hotmail.com"})) == 5
    out, err = capsys.readouterr()
    assert out == "" and "hotmail" not in err and "leak" not in err


# --- Google (Gmail v1 / Calendar v3) shapes (AC-11) ----------------------------------


def _b64u(text: str) -> str:
    import base64

    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


GMAIL_SAMPLE: dict[str, Any] = {
    "id": "18c2a3b4c5d6e7f8",
    "threadId": "18c2a3b4c5d6e7f0",
    "labelIds": ["UNREAD", "INBOX", "Label_3456789012345678901", "CATEGORY_SOCIAL"],
    "snippet": "Hi Ann, call me on +61 412 345 678",
    "historyId": "8812345",
    "internalDate": "1793520000000",
    "sizeEstimate": 4242,
    "payload": {
        "partId": "",
        "mimeType": "multipart/alternative",
        "filename": "",
        "headers": [
            {"name": "Received", "value": "from mx.real-host.io (203.0.113.9)"},
            {"name": "From", "value": "Ann Smith <ann@gmail.com>"},
            {"name": "To", "value": "Bob <bob@hotmail.com>, carol@real-host.io"},
            {"name": "Subject", "value": "Dinner with Ann"},
            {"name": "Date", "value": "Mon, 02 Nov 2026 09:20:31 +1100"},
            {"name": "Message-ID", "value": "<CAF=abc@mail.gmail.com>"},
            {"name": "Content-Type", "value": 'multipart/alternative; boundary="b1"'},
            {"name": "X-Google-Smtp-Source", "value": "AGHT+IEsecret"},
        ],
        "body": {"size": 0},
        "parts": [
            {
                "partId": "0",
                "mimeType": "text/plain",
                "filename": "",
                "headers": [{"name": "Content-Type", "value": 'text/plain; charset="UTF-8"'}],
                "body": {"size": 21, "data": _b64u("Hi Ann, see you at 12 Secret St")},
            },
            {
                "partId": "1",
                "mimeType": "application/pdf",
                "filename": "Ann-passport.pdf",
                "headers": [],
                "body": {"size": 999, "attachmentId": "ANGjdJ8wSecretAttachmentIdValue12345"},
            },
        ],
    },
}


def test_scrub_gmail_message() -> None:
    out = rf.scrub(GMAIL_SAMPLE)
    text = dumps(out)
    for secret in ("Ann", "gmail", "hotmail", "real-host", "412", "Secret", "18c2a3", "passport"):
        assert secret not in text, secret
    assert out["id"] == "f000000000000001" and len(out["id"]) == 16
    assert out["threadId"] == "f000000000000002"
    assert out["labelIds"] == ["UNREAD", "INBOX", "Label_1", "CATEGORY_SOCIAL"]
    assert out["historyId"] == "0" and out["sizeEstimate"] == 0
    names = [h["name"] for h in out["payload"]["headers"]]
    assert names == ["From", "To", "Subject", "Date", "Content-Type"]  # others dropped
    hdr = {h["name"]: h["value"] for h in out["payload"]["headers"]}
    assert hdr["From"] == "Person 1 <user1@example.com>"
    assert hdr["To"] == "Person 2 <user2@example.com>, user3@example.com"
    assert hdr["Subject"] == "Subject 1" and hdr["Content-Type"] == "multipart/alternative"
    assert hdr["Date"].endswith(":00:00 +0000")
    plain = out["payload"]["parts"][0]["body"]
    import base64

    decoded = base64.urlsafe_b64decode(plain["data"]).decode()
    assert re.fullmatch(r"Lorem ipsum dolor sit amet \d+\.", decoded)
    assert plain["size"] == len(decoded)
    att = out["payload"]["parts"][1]
    assert att["filename"].startswith("Name ") and att["body"]["attachmentId"].startswith("FAKE")
    # internalDate shifted with the same whole-week offset as the Date header, hour-floored
    ms = int(out["internalDate"])
    assert ms % 3_600_000 == 0
    assert rf.find_personal_data(out) == []
    assert rf.scrub(out) == out


def test_scrub_gmail_is_deterministic() -> None:
    assert rf.scrub(json.loads(dumps(GMAIL_SAMPLE))) == rf.scrub(GMAIL_SAMPLE)


CAL_SAMPLE: dict[str, Any] = {
    "kind": "calendar#events",
    "nextPageToken": "CigKGjVyMm04bjRiNnYwYzF4",
    "items": [
        {
            "kind": "calendar#event",
            "etag": '"3181161784712000"',
            "id": "7k3q9h2l0m4n6p8r1s5t7v9a2b_20261104T230000Z",
            "recurringEventId": "7k3q9h2l0m4n6p8r1s5t7v9a2b",
            "status": "confirmed",
            "summary": "Ann's birthday",
            "description": "<b>Bring</b> cake to 12 Secret St",
            "location": "12 Secret St",
            "htmlLink": "https://www.google.com/calendar/event?eid=abc",
            "hangoutLink": "https://meet.google.com/abc-defg-hij",
            "start": {"dateTime": "2026-11-05T10:00:00+11:00", "timeZone": "Australia/Sydney"},
            "end": {"date": "2026-11-06"},
            "transparency": "transparent",
            "eventType": "weirdFutureType",
            "attendees": [
                {"email": "ann@gmail.com", "displayName": "Ann Smith", "responseStatus": "accepted"}
            ],
        }
    ],
}


def test_scrub_calendar_events() -> None:
    out = rf.scrub(CAL_SAMPLE)
    text = dumps(out)
    for secret in ("Ann", "Secret", "gmail", "7k3q9", "3181161", "google.com", "Sydney", "cake"):
        assert secret not in text, secret
    (ev,) = out["items"]
    assert ev["id"] == "fakeevent1" and ev["recurringEventId"] == "fakeevent2"
    assert ev["etag"] == '"FAKEetag1"' and out["nextPageToken"] == "FAKEpagetoken1"
    assert (ev["kind"], ev["status"], ev["transparency"]) == (
        "calendar#event",
        "confirmed",
        "transparent",
    )
    assert ev["eventType"] != "weirdFutureType"
    assert ev["summary"] == "Subject 1" and ev["location"] == "Location 1"
    assert ev["description"].startswith("<html>")
    assert ev["hangoutLink"] == "https://example.com/meet/1"
    assert ev["attendees"][0] == {
        "email": "user1@example.com",
        "displayName": "Person 1",
        "responseStatus": "accepted",
    }
    assert ev["start"]["timeZone"] == "UTC"
    assert rf.find_personal_data(out) == []
    assert rf.scrub(out) == out


def test_graph_payloads_not_treated_as_google() -> None:
    assert rf.scrub(SAMPLE)["value"][0]["id"].startswith("FAKEId")


@pytest.mark.parametrize(
    ("payload", "kind"),
    [
        ({"id": "18c2a3b4c5d6e7f8"}, "gmail-id"),
        ({"k": "see 0123456789abcdef"}, "gmail-id"),
        ({"body": {"data": _b64u("Hello Bob, secret plans")}}, "body-data"),
        ({"body": {"data": "@@not-base64@@"}}, "body-data"),
        ({"k": "https://gmail.googleapis.com/gmail/v1/users/ann@x.io/messages"}, "google-path"),
        ({"k": "https://meet.google.com/abc-defg-hij"}, "google-path"),
        (
            {"k": "https://www.googleapis.com/calendar/v3/calendars/ann.secret/events"},
            "google-path",
        ),
        ({"k": "https://www.google.com/calendar/event?eid=x"}, "url-host"),
        ({"k": "https://mail.google.com/mail/u/0"}, "url-host"),
    ],
)
def test_guard_flags_google_shapes(payload: Any, kind: str) -> None:
    assert kind in rf.find_personal_data(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"id": "f000000000000001", "threadId": "f000000000000123"},
        {"body": {"data": _b64u("Lorem ipsum dolor sit amet 3.")}},
        {"body": {"data": _b64u("<html><body><p>Lorem ipsum dolor sit amet 4.</p></body></html>")}},
        {"k": "https://gmail.googleapis.com/gmail/v1/users/me/messages/f000000000000001/modify"},
        {"k": "https://gmail.googleapis.com/gmail/v1/users/me/labels/Label_1"},
        {"k": "https://www.googleapis.com/calendar/v3/calendars/primary/events/fakeevent1"},
        {"k": "https://oauth2.googleapis.com/token"},
        {"k": "https://accounts.google.com/o/oauth2/v2/auth"},
        {"labelIds": ["INBOX", "UNREAD", "CATEGORY_UPDATES", "Label_2"]},
        {"messagesTotal": 120, "messagesUnread": 7, "resultSizeEstimate": 2},
    ],
)
def test_guard_allows_google_fakes(payload: Any) -> None:
    assert rf.find_personal_data(payload) == []


def test_google_numbers_kept() -> None:
    out = rf.scrub({"messagesTotal": 5, "messagesUnread": 2, "threadsTotal": 4, "historyId": "7"})
    assert out == {"messagesTotal": 5, "messagesUnread": 2, "threadsTotal": 4, "historyId": "0"}


def test_google_fixture_tree_present() -> None:
    names = {
        p.relative_to(FIXTURES / "google").as_posix() for p in (FIXTURES / "google").rglob("*.json")
    }
    assert {
        "gmail/labels.json",
        "gmail/label_inbox.json",
        "gmail/messages_list.json",
        "gmail/message_metadata.json",
        "gmail/message_full.json",
        "gmail/profile.json",
        "calendar/events_page.json",
        "calendar/event_detail.json",
    } <= names
