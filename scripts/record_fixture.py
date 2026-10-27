"""Scrub a live Microsoft Graph JSON payload into a committable test fixture (CC-fixtures).

Reads ONE JSON document on stdin (what a Graph GET returned), writes the scrubbed fixture to
stdout. Nothing is written anywhere else: the raw payload only ever lives in this process.
Output is checked with ``find_personal_data`` before printing; on any finding the script prints
only a count to stderr and exits 3 (it never echoes input values).

Deterministic and idempotent: same input -> same output, and ``scrub(scrub(x)) == scrub(x)``.

Usage (inside the devcontainer): ``<graph json> | just record-fixture > tests/fixtures/...``.
Policy: docs/architecture/core-components/CC-fixtures.md. Stdlib only.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

# --- policy constants ---------------------------------------------------------------

#: Enum-like keys whose values are kept only when in the allowlist.
ENUMS: dict[str, frozenset[str]] = {
    "type": frozenset(
        {"singleInstance", "occurrence", "exception", "seriesMaster"}
        | {"required", "optional", "resource"}
    ),
    "showAs": frozenset({"free", "tentative", "busy", "oof", "workingElsewhere", "unknown"}),
    "response": frozenset(
        {"none", "organizer", "tentativelyAccepted", "accepted", "declined", "notResponded"}
    ),
    "contentType": frozenset({"text", "html"}),
    "importance": frozenset({"low", "normal", "high"}),
    "sensitivity": frozenset({"normal", "personal", "private", "confidential"}),
    "locationType": frozenset(
        {"default", "conferenceRoom", "homeAddress", "businessAddress", "geoCoordinates"}
        | {"streetAddress", "hotel", "restaurant", "localBusiness", "postalAddress"}
    ),
    "uniqueIdType": frozenset({"unknown", "locationStore", "directory", "private", "bing"}),
    "inferenceClassification": frozenset({"focused", "other"}),
    "onlineMeetingProvider": frozenset(
        {"unknown", "teamsForBusiness", "skypeForBusiness", "skypeForConsumer"}
    ),
    "flagStatus": frozenset({"notFlagged", "complete", "flagged"}),
    "wellKnownName": frozenset(
        {"inbox", "drafts", "sentitems", "deleteditems", "junkemail", "archive", "outbox"}
    ),
}
WELL_KNOWN_FOLDERS = frozenset(
    {"Inbox", "Drafts", "Sent Items", "Deleted Items", "Junk Email", "Archive", "Outbox"}
    | {"Conversation History", "Scheduled", "Search Folders", "Notes"}
)
TZ_KEYS = frozenset({"timeZone", "originalStartTimeZone", "originalEndTimeZone"})
TZ_RE = re.compile(
    r"^(?:UTC|[A-Z][A-Za-z_]+(?:/[A-Za-z0-9_+\-]+)+"
    r"|[A-Z][A-Za-z.]*(?: [A-Z][A-Za-z.]*)* Standard Time)$"
)
ERROR_CODE_RE = re.compile(
    r"^(?:Error|Invalid|Unauthenticated|Unauthorized|Forbidden|Access|Request|Service"
    r"|Throttl|Mailbox|Resource|Item|Bad|General|Unknown|Authentication)[A-Za-z]{0,60}$"
)
GRAPH_HOST = "graph.microsoft.com"
#: Graph URL path segments kept verbatim; anything else is treated as an id.
GRAPH_SEGMENTS = frozenset(
    {"v1.0", "beta", "me", "users", "messages", "mailFolders", "childFolders", "events"}
    | {"calendarView", "calendars", "calendar", "instances", "attachments", "$metadata"}
    | {"delta", "$value", "$count"}
    | ENUMS["wellKnownName"]
)
QUERY_KEEP = frozenset({"$top", "$skip", "$select", "$orderby", "$count", "$expand"})
QUERY_TOKENS = frozenset({"$skiptoken", "$skipToken", "$deltatoken", "$deltaToken"})
QUERY_TIMES = frozenset({"startDateTime", "endDateTime", "startdatetime", "enddatetime"})
STRUCT_VALUE_RE = re.compile(r"^[A-Za-z0-9,. /]{0,200}$")

#: Fixed anchor (a Monday): the earliest timestamp's week is moved to this week.
ANCHOR = date(2026, 1, 5)
TIMESTAMP_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})((?:T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,7})?)?)?(?:Z|[+-]\d{2}:\d{2})?)$"
)
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
OUTLOOK_ID_RE = re.compile(r"^(?:AQMk|AAMk|AAQk|AAkA)[A-Za-z0-9+/=_\-]{8,}$")

# Fake value shapes (recognised so scrubbing is idempotent). Group 1 is the counter.
FAKES: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"^user(\d+)@example\.com$"),
    "person": re.compile(r"^Person (\d+)$"),
    "subject": re.compile(r"^Subject (\d+)$"),
    "lorem": re.compile(
        r"^(?:<html><body><p>)?Lorem ipsum dolor sit amet (\d+)\.(?:</p></body></html>)?$"
    ),
    "location": re.compile(r"^Location (\d+)$"),
    "name": re.compile(r"^Name (\d+)$"),
    "text": re.compile(r"^Text (\d+)$"),
    "meet": re.compile(r"^https://example\.com/meet/(\d+)$"),
    "link": re.compile(r"^https://example\.com/link/(\d+)$"),
    "id": re.compile(r"^FAKEId0*(\d+)=*$"),
    "uuid": re.compile(r"^00000000-0000-4000-8000-(\d{12})$"),
    "etag": re.compile(r'^W/"FAKEetag(\d+)"$'),
    "token": re.compile(r"^FAKEskiptoken(\d+)$"),
}


def _fmt(kind: str, n: int, original: str = "") -> str:
    if kind == "email":
        return f"user{n}@example.com"
    if kind == "person":
        return f"Person {n}"
    if kind == "subject":
        return f"Subject {n}"
    if kind == "lorem":
        text = f"Lorem ipsum dolor sit amet {n}."
        return f"<html><body><p>{text}</p></body></html>" if "<" in original else text
    if kind in ("location", "name", "text"):
        return f"{kind.capitalize()} {n}"
    if kind in ("meet", "link"):
        return f"https://example.com/{kind}/{n}"
    if kind == "id":  # same length class and base64-ish charset, recognisable FAKE prefix
        pad = len(original) - len(original.rstrip("="))
        digits = str(n)
        width = max(len(original) - pad - len("FAKEId"), len(digits))
        return "FAKEId" + digits.rjust(width, "0") + "=" * pad
    if kind == "uuid":
        return f"00000000-0000-4000-8000-{n:012d}"
    if kind == "etag":
        return f'W/"FAKEetag{n}"'
    if kind == "token":
        return f"FAKEskiptoken{n}"
    raise ValueError(kind)


# --- scrubber -----------------------------------------------------------------------


def _strings(obj: Any) -> Iterator[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _is_sentinel(year: int) -> bool:
    return year < 1900 or year >= 9000


def _parse_date(s: str) -> date | None:
    m = TIMESTAMP_RE.match(s)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _embedded_strings(s: str) -> Iterator[str]:
    """Strings reachable from a leaf, including Graph URL query values."""
    yield s
    if s.startswith("https://"):
        for _, v in parse_qsl(urlsplit(s).query, keep_blank_values=True):
            yield v


@dataclass
class Scrubber:
    """One scrub run. Same-valued inputs map to the same fake within a payload."""

    used: dict[str, set[int]] = field(default_factory=dict)
    maps: dict[str, dict[str, str]] = field(default_factory=dict)
    shift: timedelta = timedelta(0)

    @classmethod
    def for_payload(cls, payload: Any) -> Scrubber:
        sc = cls()
        dates: list[date] = []
        for s in _strings(payload):
            for e in _embedded_strings(s):
                for kind, rx in FAKES.items():
                    m = rx.match(e)
                    if m:
                        sc.used.setdefault(kind, set()).add(int(m[1]))
                d = _parse_date(e)
                if d is not None and not _is_sentinel(d.year):
                    dates.append(d)
        if dates:
            first = min(dates)
            monday = first - timedelta(days=first.weekday())
            sc.shift = ANCHOR - monday
        return sc

    def fake(self, kind: str, value: str) -> str:
        if FAKES[kind].match(value):
            return value
        mapping = self.maps.setdefault(kind, {})
        if value not in mapping:
            used = self.used.setdefault(kind, set())
            n = 1
            while n in used:
                n += 1
            used.add(n)
            mapping[value] = _fmt(kind, n, value)
        return mapping[value]

    def timestamp(self, value: str) -> str | None:
        m = TIMESTAMP_RE.match(value)
        d = _parse_date(value)
        if m is None or d is None:
            return None
        if _is_sentinel(d.year):
            return value
        return (d + self.shift).isoformat() + m[4]

    # URLs -----------------------------------------------------------------

    def graph_url(self, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.hostname != GRAPH_HOST:
            return self.fake("link", value)
        segs = [self._segment(unquote(s)) for s in parts.path.split("/")]
        query: list[tuple[str, str]] = []
        for k, v in parse_qsl(parts.query, keep_blank_values=True):
            if k in QUERY_KEEP and STRUCT_VALUE_RE.match(v):
                query.append((k, v))
            elif k in QUERY_TOKENS:
                query.append((k, self.fake("token", v)))
            elif k in QUERY_TIMES:
                query.append((k, self.timestamp(v) or "2026-01-05T00:00:00Z"))
            elif k in QUERY_KEEP or k.startswith("$"):
                query.append((k, "FAKE"))
            # unknown parameters are dropped
        path = "/".join(quote(s, safe="$.()',=") for s in segs)
        return urlunsplit(("https", GRAPH_HOST, path, urlencode(query, quote_via=quote), ""))

    def _segment(self, seg: str) -> str:
        if seg == "" or seg in GRAPH_SEGMENTS:
            return seg
        if EMAIL_RE.match(seg):
            return self.fake("email", seg)
        return self.fake("id", seg)

    def odata_context(self, value: str) -> str:
        base, _, frag = value.partition("#")
        base_out = self.graph_url(base)
        if not frag:
            return base_out

        def literal(m: re.Match[str]) -> str:
            raw = unquote(m[1])
            if raw in ENUMS["wellKnownName"]:
                out = raw
            elif EMAIL_RE.match(raw):
                out = self.fake("email", raw)
            else:
                out = self.fake("id", raw)
            return "'" + quote(out, safe="=") + "'"

        frag = re.sub(r"'([^']*)'", literal, frag)
        if not re.fullmatch(r"[A-Za-z0-9_$.(),/@'%=+\-]*", frag):
            frag = "redacted"
        return f"{base_out}#{frag}"

    # leaves ---------------------------------------------------------------

    def leaf(self, value: str, path: tuple[str, ...]) -> str:
        key = path[-1] if path else ""
        parent = path[-2] if len(path) > 1 else ""
        if value == "":
            return value
        if key.startswith("@odata."):
            if key == "@odata.context":
                return self.odata_context(value)
            if key == "@odata.etag":
                return self.fake("etag", value)
            if key == "@odata.type":
                return value if re.fullmatch(r"#?microsoft\.graph\.[A-Za-z]+", value) else "#x"
            return self.graph_url(value)
        shifted = self.timestamp(value)
        if shifted is not None:
            return shifted
        if key in ENUMS and value in ENUMS[key]:
            return value
        if key in TZ_KEYS:
            return value if TZ_RE.match(value) else "UTC"
        if key == "code" and parent in ("error", "innerError") and ERROR_CODE_RE.match(value):
            return value
        if UUID_RE.match(value):
            return self.fake("uuid", value)
        idkey = key in ("id", "changeKey", "iCalUId") or (key.endswith("Id") and key != "Id")
        if idkey or OUTLOOK_ID_RE.match(value) or value.startswith("FAKEId"):
            return self.fake("id", value)
        if EMAIL_RE.match(value) or key == "address":
            return self.fake("email", value)
        if key in ("joinUrl", "joinWebUrl", "onlineMeetingUrl"):
            return self.fake("meet", value)
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", value):
            return self.graph_url(value)
        if key == "name" or (key == "displayName" and parent == "emailAddress"):
            return self.fake("person", value)
        if key == "displayName":
            if parent in ("location", "locations"):
                return self.fake("location", value)
            if value in WELL_KNOWN_FOLDERS:
                return value
            return self.fake("name", value)
        if key == "subject":
            return self.fake("subject", value)
        if key in ("content", "bodyPreview", "preview", "message"):
            return self.fake("lorem", value)
        return self.fake("text", value)

    def walk(self, obj: Any, path: tuple[str, ...] = ()) -> Any:
        if isinstance(obj, dict):
            return {k: self.walk(v, (*path, str(k))) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.walk(v, path) for v in obj]
        if isinstance(obj, str):
            return self.leaf(obj, path)
        return obj  # bool, int, float, None


def scrub(payload: Any) -> Any:
    """Return a scrubbed deep copy of a Graph JSON payload (deterministic, idempotent)."""
    return Scrubber.for_payload(payload).walk(payload)


# --- guard --------------------------------------------------------------------------

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "contoso.com")
ALLOWED_URL_HOSTS = ("example.com", "example.org", GRAPH_HOST, "teams.microsoft.com")
EMAIL_ANY_RE = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+)")
CONSUMER_DOMAIN_RE = re.compile(
    r"\b(?:hotmail|outlook|live|gmail|googlemail|msn)\."
    r"(?:com|net|org|co\.[a-z]{2}|com\.[a-z]{2}|[a-z]{2})\b",
    re.IGNORECASE,
)
PHONE_RES = (
    re.compile(r"(?<![\w-])\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?(?:[\s.\-]?\d{2,4}){2,4}(?![\w-])"),
    re.compile(r"\(\d{2,4}\)\s?\d{3,4}[\s.\-]\d{3,4}"),
    re.compile(r"(?<![\w.\-:])\d{3,4}[ .]\d{3}[ .]\d{3,4}(?![\w.\-:])"),
)
URL_RE = re.compile(r"https?://([^/\s\"'<>?#]+)", re.IGNORECASE)
REAL_ID_RE = re.compile(r"(?:AQMk|AAMk)[A-Za-z0-9+/=_\-]{36,}")
DENYLIST_ENV = "HOOT_FIXTURE_DENYLIST"


def _host_allowed(host: str, allowed: Iterable[str]) -> bool:
    host = host.lower().rsplit("@", 1)[-1].split(":", 1)[0]
    return any(host == a or host.endswith("." + a) for a in allowed)


def find_personal_data(obj: Any, denylist: Iterable[str] = ()) -> list[str]:
    """Return finding *kinds* (never values) for strings that look like personal data."""
    deny = [d.lower() for d in denylist if d.strip()]
    found: list[str] = []
    for raw in _strings(obj):
        s = unquote(raw)
        for m in EMAIL_ANY_RE.finditer(s):
            if not _host_allowed(m[1], ALLOWED_EMAIL_DOMAINS):
                found.append("email")
        if CONSUMER_DOMAIN_RE.search(s):
            found.append("consumer-domain")
        if any(rx.search(s) for rx in PHONE_RES):
            found.append("phone")
        for m in URL_RE.finditer(s):
            if not _host_allowed(m[1], ALLOWED_URL_HOSTS):
                found.append("url-host")
        if REAL_ID_RE.search(s):
            found.append("real-outlook-id")
        low = s.lower()
        if any(d in low for d in deny):
            found.append("denylist")
    return found


def load_denylist(environ: Mapping[str, str] | None = None) -> list[str]:
    """Owner-local denylist: one term per line in the file named by ``HOOT_FIXTURE_DENYLIST``."""
    env = os.environ if environ is None else environ
    path = env.get(DENYLIST_ENV)
    if not path:
        return []
    with open(path, encoding="utf-8") as fh:
        return [ln.strip() for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]


# --- CLI ----------------------------------------------------------------------------


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, UnicodeDecodeError):
        print("record_fixture: stdin is not valid JSON", file=sys.stderr)
        return 2
    out = scrub(payload)
    findings = find_personal_data(out, load_denylist())
    if findings:
        print(f"record_fixture: refusing, {len(findings)} guard finding(s)", file=sys.stderr)
        return 3
    sys.stdout.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
