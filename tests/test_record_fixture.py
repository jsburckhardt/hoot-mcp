"""Fixture scrubber (scripts/record_fixture.py) tests and the fixture guard (CC-fixtures)."""

from __future__ import annotations

import importlib.util
import io
import json
import random
import re
import string
import sys
from pathlib import Path
from typing import Any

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


# --- fixture guard over every committed fixture ---------------------------------------


def _fixture_files() -> list[Path]:
    return sorted(FIXTURES.rglob("*.json"))


def test_fixture_tree_is_not_empty() -> None:
    assert len(_fixture_files()) >= 12


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.relative_to(FIXTURES).as_posix())
def test_fixture_guard(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    findings = rf.find_personal_data(data, rf.load_denylist())
    assert not findings, f"{path.name}: personal-data findings {sorted(set(findings))}"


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
        ("https://evil.example.net/x", "url-host"),
        ("https://outlook.live.com/owa/?ItemID=1", "url-host"),
        ("AQMkADAwATM0MDAAMS1iNTcwLWI2NTEtMDACLTAwCgAuAAAD", "real-outlook-id"),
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
    # timezones: real tz names kept, garbage replaced
    assert v0["start"]["timeZone"] == "Australia/Sydney" and v1["start"]["timeZone"] == "UTC"
    # timestamps shifted by a whole number of weeks; sentinel kept
    assert v0["start"]["dateTime"] == "2026-01-07T09:30:00.0000000"
    assert v1["start"]["dateTime"] == "2026-01-14T09:30:00.0000000"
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


# --- CLI ----------------------------------------------------------------------------------


def _run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], text: str) -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    monkeypatch.delenv(rf.DENYLIST_ENV, raising=False)
    code: int = rf.main()
    return code


def test_cli_scrubs_stdin_to_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(monkeypatch, capsys, dumps(SAMPLE)) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == rf.scrub(SAMPLE) and err == ""


def test_cli_rejects_bad_json_without_echo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(monkeypatch, capsys, "{ann@hotmail.com") == 2
    out, err = capsys.readouterr()
    assert out == "" and "hotmail" not in err


def test_cli_refuses_when_guard_fires(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    deny = tmp_path / "deny.txt"
    deny.write_text("Subject\n", encoding="utf-8")  # every scrubbed subject trips it
    monkeypatch.setattr(sys, "stdin", io.StringIO(dumps({"subject": "x"})))
    monkeypatch.setenv(rf.DENYLIST_ENV, str(deny))
    assert rf.main() == 3
    out, err = capsys.readouterr()
    assert out == "" and "Subject" not in err
