"""Scrub a live Microsoft Graph or Gmail/Google Calendar JSON payload into a test fixture
(CC-fixtures).

Reads ONE JSON document on stdin (what a Graph GET returned), writes the scrubbed fixture to
stdout. Nothing is written anywhere else: the raw payload only ever lives in this process.
Output is checked with ``find_personal_data`` before printing. Exit codes (stderr messages are
fixed and never echo input values): 2 bad JSON, 3 guard findings (count only), 4 no owner-local
denylist (``HOOT_FIXTURE_DENYLIST`` unset, missing or empty), 5 internal error while scrubbing.

Deterministic and idempotent: same input -> same output, and ``scrub(scrub(x)) == scrub(x)``.

Usage (inside the devcontainer): ``<graph json> | just record-fixture > tests/fixtures/...``.
Policy: docs/architecture/core-components/CC-fixtures.md. Stdlib only.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import encodings.idna
import json
import os
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime, getaddresses, parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

# --- policy constants ---------------------------------------------------------------

#: Enum-like keys whose values are kept only when in the allowlist.
ENUMS: dict[str, frozenset[str]] = {
    "type": frozenset(
        {"singleInstance", "occurrence", "exception", "seriesMaster"}
        | {"required", "optional", "resource"}
        | {"system", "user"}  # Gmail label type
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
    # Google (Gmail v1 / Calendar v3)
    "kind": frozenset({"calendar#event", "calendar#events"}),
    "status": frozenset({"confirmed", "tentative", "cancelled"})
    | frozenset({"NOT_FOUND", "UNAUTHENTICATED", "PERMISSION_DENIED", "RESOURCE_EXHAUSTED"})
    | frozenset({"INVALID_ARGUMENT", "INTERNAL", "UNAVAILABLE", "FAILED_PRECONDITION"}),
    "transparency": frozenset({"opaque", "transparent"}),
    "responseStatus": frozenset({"needsAction", "declined", "tentative", "accepted"}),
    "eventType": frozenset(
        {"default", "outOfOffice", "focusTime", "workingLocation", "fromGmail", "birthday"}
    ),
    "entryPointType": frozenset({"video", "phone", "sip", "more"}),
    "messageListVisibility": frozenset({"show", "hide"}),
    "labelListVisibility": frozenset({"labelShow", "labelShowIfUnread", "labelHide"}),
    "reason": frozenset({"notFound", "authError", "forbidden", "insufficientPermissions"})
    | frozenset({"rateLimitExceeded", "userRateLimitExceeded", "badRequest", "invalid"})
    | frozenset({"backendError", "required", "quotaExceeded"}),
    "domain": frozenset({"global", "usageLimits", "calendar"}),
    "accessRole": frozenset({"owner", "writer", "reader", "freeBusyReader", "none"}),
}
#: Gmail system label ids (also their names), kept verbatim.
GMAIL_SYSTEM_LABELS = frozenset(
    {"INBOX", "UNREAD", "SENT", "DRAFT", "TRASH", "SPAM", "STARRED", "IMPORTANT", "CHAT"}
    | {"CATEGORY_PERSONAL", "CATEGORY_SOCIAL", "CATEGORY_PROMOTIONS", "CATEGORY_UPDATES"}
    | {"CATEGORY_FORUMS"}
)
WELL_KNOWN_FOLDERS = frozenset(
    {"Inbox", "Drafts", "Sent Items", "Deleted Items", "Junk Email", "Archive", "Outbox"}
    | {"Conversation History", "Scheduled", "Search Folders", "Notes"}
)
TZ_KEYS = frozenset({"timeZone", "originalStartTimeZone", "originalEndTimeZone"})
#: Recorded timezones reveal where the owner lives: every value becomes one of these.
NEUTRAL_TZ = frozenset({"UTC", "Etc/UTC"})
#: Closed set of Graph error codes kept verbatim (everything else -> "Text N").
ERROR_CODES = frozenset(
    {"InvalidAuthenticationToken", "ErrorItemNotFound", "ErrorAccessDenied", "Forbidden"}
    | {"Unauthorized", "Authorization_RequestDenied", "BadRequest", "ErrorInvalidRequest"}
    | {"ErrorInvalidIdMalformed", "ErrorInvalidUser", "ErrorInvalidParameter", "itemNotFound"}
    | {"ResourceNotFound", "Request_ResourceNotFound", "TooManyRequests", "activityLimitReached"}
    | {"ApplicationThrottled", "MailboxConcurrency", "ErrorServerBusy", "serviceNotAvailable"}
    | {"ServiceUnavailable", "generalException", "InternalServerError", "UnknownError"}
    | {"ErrorMailboxStoreUnavailable", "ErrorQuotaExceeded", "ErrorInternalServerError"}
    | {"invalidRequest", "accessDenied", "unauthenticated", "notSupported", "badRequest"}
)
GRAPH_HOST = "graph.microsoft.com"
#: Graph URL path segments kept verbatim; anything else is treated as an id.
GRAPH_SEGMENTS = frozenset(
    {"v1.0", "beta", "me", "users", "messages", "mailFolders", "childFolders", "events"}
    | {"calendarView", "calendars", "calendar", "instances", "attachments", "$metadata"}
    | {"delta", "$value", "$count", "$entity"}
    | ENUMS["wellKnownName"]
)
#: Gmail v1 / Calendar v3 property names (docs/work/20261102-gmail/plan.md, fixture plan).
GOOGLE_KEYS = frozenset(
    {"labelIds", "threadId", "historyId", "internalDate", "sizeEstimate", "snippet"}
    | {"payload", "partId", "mimeType", "filename", "headers", "attachmentId", "parts", "data"}
    | {"nextPageToken", "resultSizeEstimate", "messages", "labels", "emailAddress"}
    | {"messagesTotal", "messagesUnread", "threadsTotal", "threadsUnread"}
    | {"labelListVisibility", "messageListVisibility", "summary", "description", "htmlLink"}
    | {"hangoutLink", "conferenceData", "entryPoints", "entryPointType", "uri", "label"}
    | {"conferenceId", "conferenceSolution", "recurringEventId", "originalStartTime"}
    | {"responseStatus", "transparency", "iCalUID", "etag", "kind", "items", "email"}
    | {"displayName", "self", "optional", "organizer", "creator", "attendees", "eventType"}
    | {"created", "updated", "nextSyncToken", "accessRole", "errors", "reason", "domain"}
    | {"status", "visibility", "value"}
)
#: Gmail headers kept (by name, case-insensitive); every other header is dropped.
HEADER_KEEP = frozenset(
    {"from", "to", "cc", "subject", "date", "content-type", "content-transfer-encoding"}
    | {"mime-version"}
)
TRANSFER_ENCODINGS = frozenset({"7bit", "8bit", "binary", "base64", "quoted-printable"})
MIME_RE = re.compile(
    r"^(?:text|multipart|image|application|audio|video|message)/[a-z0-9][a-z0-9.+\-]{0,63}$"
)
HEX_ID_RE = re.compile(r"^[0-9a-f]{8,32}$")
EVENT_ID_RE = re.compile(r"^[a-v0-9]{5,1024}(?:_\d{8}(?:T\d{6}Z)?)?$")
INTERNAL_DATE_RE = re.compile(r"^\d{1,15}$")
#: Keys whose presence marks a Google payload (Graph never uses them).
GOOGLE_MARKERS = frozenset(
    {"labelIds", "threadId", "internalDate", "messagesTotal", "nextPageToken", "iCalUID"}
    | {"htmlLink", "resultSizeEstimate", "historyId", "labelListVisibility", "mimeType"}
)
#: Graph property / annotation names (from the fixtures and the v1.0 message, event,
#: mailFolder, recipient, location and error resources). Keys outside KEY_RE must be here.
GRAPH_KEYS = frozenset(
    {"@odata.context", "@odata.nextLink", "@odata.deltaLink", "@odata.etag", "@odata.type"}
    | {"@odata.count", "@odata.id", "@odata.mediaContentType", "@removed"}
    | {"request-id", "client-request-id"}  # Graph innerError; hyphenated by Graph itself
    | {"id", "value", "error", "code", "message", "innerError", "date", "details", "target"}
    | {"subject", "body", "bodyPreview", "content", "contentType", "uniqueBody", "from"}
    | {"sender", "toRecipients", "ccRecipients", "bccRecipients", "replyTo", "emailAddress"}
    | {"name", "address", "receivedDateTime", "sentDateTime", "createdDateTime"}
    | {"lastModifiedDateTime", "isRead", "isDraft", "hasAttachments", "importance"}
    | {"inferenceClassification", "conversationId", "conversationIndex", "parentFolderId"}
    | {"internetMessageId", "webLink", "categories", "changeKey", "flag", "flagStatus"}
    | {"isDeliveryReceiptRequested", "isReadReceiptRequested", "displayName"}
    | {"childFolderCount", "unreadItemCount", "totalItemCount", "sizeInBytes", "isHidden"}
    | {"wellKnownName", "start", "end", "dateTime", "timeZone", "isAllDay", "isCancelled"}
    | {"isOrganizer", "showAs", "type", "seriesMasterId", "location", "locations"}
    | {"locationType", "uniqueId", "uniqueIdType", "locationUri", "locationEmailAddress"}
    | {"organizer", "attendees", "status", "response", "time", "onlineMeeting", "joinUrl"}
    | {"isOnlineMeeting", "onlineMeetingProvider", "onlineMeetingUrl", "originalStartTimeZone"}
    | {"originalEndTimeZone", "reminderMinutesBeforeStart", "isReminderOn", "sensitivity"}
    | {"responseRequested", "responseStatus", "recurrence", "pattern", "range", "iCalUId"}
    | {"interval", "month", "dayOfMonth", "daysOfWeek", "firstDayOfWeek", "index"}
    | {"startDate", "endDate", "numberOfOccurrences", "recurrenceTimeZone", "size"}
    | {"sequence", "coordinates", "latitude", "longitude", "altitude", "accuracy"}
    | {"altitudeAccuracy", "street", "city", "state", "countryOrRegion", "postalCode"}
    | {"allowNewTimeProposals", "hideAttendees", "transactionId", "occurrenceId"}
    | {"originalStart", "webLink", "contentId", "contentLocation", "isInline"}
    | GOOGLE_KEYS
)
KEY_RE = re.compile(r"^[@$A-Za-z][A-Za-z0-9_.@]*$")
CAMEL_RE = re.compile(r"^[a-z][A-Za-z0-9]{0,39}$")
#: Numbers are zeroed (fail closed) unless their key is listed here or ends in ``Count``.
NUMERIC_KEEP = frozenset(
    {"size", "sizeInBytes", "reminderMinutesBeforeStart", "sequence", "interval"}
    | {"dayOfMonth", "month", "numberOfOccurrences", "index", "@odata.count"}
    | {"messagesTotal", "messagesUnread", "threadsTotal", "threadsUnread"}
    | {"resultSizeEstimate", "code"}  # code: Google error HTTP status
)
SENSITIVE_NUM_RE = re.compile(
    r"(?i)^(?:latitude|longitude|altitude|accuracy|altitudeAccuracy"
    r"|postalCode|.*phone.*)$"
)
QUERY_KEEP = frozenset({"$top", "$skip", "$select", "$orderby", "$count", "$expand"})
QUERY_TOKENS = frozenset({"$skiptoken", "$skipToken", "$deltatoken", "$deltaToken"})
QUERY_TIMES = frozenset({"startDateTime", "endDateTime", "startdatetime", "enddatetime"})
_IDENT = r"[a-z][A-Za-z0-9]{0,39}(?:/[a-z][A-Za-z0-9]{0,39})*"
#: $select/$orderby/$expand: comma-separated camelCase identifiers (+ asc/desc for $orderby).
QUERY_VALUE_RES: dict[str, re.Pattern[str]] = {
    "$select": re.compile(rf"^{_IDENT}(?:,{_IDENT})*$"),
    "$expand": re.compile(rf"^{_IDENT}(?:,{_IDENT})*$"),
    "$orderby": re.compile(rf"^{_IDENT}(?: (?:asc|desc))?(?:,{_IDENT}(?: (?:asc|desc))?)*$"),
    "$top": re.compile(r"^\d{1,4}$"),
    "$skip": re.compile(r"^\d{1,6}$"),
    "$count": re.compile(r"^(?:true|false)$"),
}

#: Fixed anchor (a Monday): the earliest timestamp's week is moved to this week.
ANCHOR = date(2026, 1, 5)
#: Dates further than this from the payload median are clamped to the median.
CLAMP = timedelta(days=730)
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
    "key": re.compile(r"^key(\d+)$"),
    # Google shapes
    "gid": re.compile(r"^f0{6}0*([1-9]\d*)$"),  # Gmail hex ids: same length, still hex
    "label": re.compile(r"^Label_([1-9]\d{0,3})$"),  # real user labels have long numbers
    "event": re.compile(r"^fakeevent(\d+)$"),  # base32hex-safe [a-v0-9]
    "getag": re.compile(r'^"FAKEetag(\d+)"$'),
    "ptoken": re.compile(r"^FAKEpagetoken(\d+)$"),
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
    if kind == "key":
        return f"key{n}"
    if kind == "gid":
        digits = str(n)
        return "f" + digits.rjust(max(len(original) - 1, len(digits) + 6), "0")
    if kind == "label":
        return f"Label_{n}"
    if kind == "event":
        return f"fakeevent{n}"
    if kind == "getag":
        return f'"FAKEetag{n}"'
    if kind == "ptoken":
        return f"FAKEpagetoken{n}"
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


def _numbers(obj: Any, key: str = "") -> Iterator[tuple[str, int | float]]:
    """(nearest key, number) for every non-bool number in ``obj``."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _numbers(v, str(k))
    elif isinstance(obj, list):
        for v in obj:
            yield from _numbers(v, key)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        yield key, obj


def key_allowed(key: str) -> bool:
    """CC-fixtures key rule: ``KEY_RE`` and (known Graph name or camelCase <= 40 chars)."""
    if key in GRAPH_KEYS:
        return True
    return bool(KEY_RE.match(key)) and bool(CAMEL_RE.match(key))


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


def _round_hour(suffix: str) -> str:
    """Floor the time part of a timestamp suffix to the hour, keeping its exact format."""
    return re.sub(r"(T\d{2}):(\d{2})(?::(\d{2})(\.\d+)?)?", _zero_minutes, suffix, count=1)


def _zero_minutes(m: re.Match[str]) -> str:
    out = f"{m[1]}:00"
    if m[3] is not None:
        out += ":00"
    if m[4] is not None:
        out += "." + "0" * (len(m[4]) - 1)
    return out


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
    median: date | None = None
    google: bool = False

    @classmethod
    def for_payload(cls, payload: Any) -> Scrubber:
        sc = cls()
        sc.google = _is_google(payload)
        dates: list[date] = list(_google_dates(payload)) if sc.google else []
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
            dates.sort()
            sc.median = dates[(len(dates) - 1) // 2]
            first = min(sc._clamp(d) for d in dates)
            monday = first - timedelta(days=first.weekday())
            sc.shift = ANCHOR - monday
        return sc

    def _clamp(self, d: date) -> date:
        if self.median is not None and abs(d - self.median) > CLAMP:
            return self.median
        return d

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
        return (self._clamp(d) + self.shift).isoformat() + _round_hour(m[4])

    def key(self, key: str) -> str:
        return key if key_allowed(key) else self.fake("key", key)

    def _shift_dt(self, dt: datetime) -> datetime:
        day = self._clamp(dt.date()) + self.shift
        return datetime.combine(
            day, dt.time().replace(minute=0, second=0, microsecond=0), dt.tzinfo
        )

    # Google ---------------------------------------------------------------

    def internal_date(self, value: str) -> str:
        """Gmail ``internalDate`` (ms epoch string): shifted like timestamps, hour-floored."""
        if not INTERNAL_DATE_RE.match(value):
            return "0"
        try:
            dt = datetime.fromtimestamp(int(value) / 1000, UTC)
        except (OverflowError, OSError, ValueError):
            return "0"
        return str(int(self._shift_dt(dt).timestamp()) * 1000)

    def rfc2822(self, value: str) -> str:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return "Mon, 05 Jan 2026 00:00:00 +0000"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return format_datetime(self._shift_dt(dt.astimezone(UTC)))

    def addresses(self, value: str) -> str:
        out = []
        for name, address in getaddresses([value]):
            if not address and not name:
                continue
            fake_addr = self.fake("email", address or name)
            out.append(f"{self.fake('person', name)} <{fake_addr}>" if name else fake_addr)
        return ", ".join(out)

    def header(self, name: str, value: str) -> str:
        low = name.lower()
        if low in ("from", "to", "cc"):
            return self.addresses(value)
        if low == "subject":
            return self.fake("subject", value)
        if low == "date":
            return self.rfc2822(value)
        if low == "content-type":
            media = value.split(";", 1)[0].strip().lower()
            m = re.search(r'(?i)charset="?([A-Za-z0-9_\-]{1,40})"?', value)
            media = media if MIME_RE.match(media) else "application/octet-stream"
            return f"{media}; charset={m[1].lower()}" if m else media
        if low == "content-transfer-encoding":
            return value.lower() if value.lower() in TRANSFER_ENCODINGS else "8bit"
        return "1.0"  # mime-version

    def headers(self, value: list[Any]) -> list[Any]:
        """Keep allowlisted ``{name, value}`` headers with faked values; drop the rest."""
        out: list[Any] = []
        for h in value:
            if not isinstance(h, dict):
                continue
            name, val = h.get("name"), h.get("value")
            if isinstance(name, str) and isinstance(val, str) and name.lower() in HEADER_KEEP:
                out.append({"name": name, "value": self.header(name, val)})
        return out

    def body_data(self, value: str) -> str:
        """base64url body: decode, replace with lorem (HTML kept HTML), re-encode."""
        try:
            raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
            text = raw.decode("utf-8", errors="replace")
        except (binascii.Error, ValueError):
            text = ""
        fake = self.fake("lorem", text) if text else self.fake("lorem", value)
        return base64.urlsafe_b64encode(fake.encode()).decode()

    def gbody(self, body: dict[str, Any], path: tuple[str, ...]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in body.items():
            nk = self.key(str(k))
            if nk == "data" and isinstance(v, str):
                out[nk] = self.body_data(v)
            elif nk != "size":
                out[nk] = self.walk(v, (*path, nk))
        if "size" in body:
            data = out.get("data")
            size = len(base64.urlsafe_b64decode(data)) if isinstance(data, str) else 0
            out["size"] = size if isinstance(body["size"], int) else body["size"]
        return out

    def google_leaf(self, value: str, key: str, parent: str) -> str | None:
        """Google-specific leaf rules; ``None`` = fall through to the generic rules."""
        if key == "historyId":
            return "0"
        if key == "partId":
            return value if re.match(r"^[0-9.]{1,20}$", value) else ""
        if key == "internalDate":
            return self.internal_date(value)
        if key in ("id", "threadId", "labelIds") or parent == "labelIds":
            if value in GMAIL_SYSTEM_LABELS:
                return value
            if re.match(r"^Label_\d+$", value) or key == "labelIds":
                return self.fake("label", value)
        if key in ("id", "threadId") and HEX_ID_RE.match(value):
            return self.fake("gid", value)
        if key in ("id", "recurringEventId") and EVENT_ID_RE.match(value):
            return self.fake("event", value)
        if key == "name" and value in GMAIL_SYSTEM_LABELS:
            return value
        if key == "name" and parent in ("labels", ""):
            return self.fake("name", value)
        if key == "etag":
            return self.fake("getag", value)
        if key in ("nextPageToken", "nextSyncToken", "pageToken"):
            return self.fake("ptoken", value)
        if key == "summary":
            return self.fake("subject", value)
        if key in ("description", "snippet"):
            return self.fake("lorem", value)
        if key == "location":
            return self.fake("location", value)
        if key in ("hangoutLink", "uri"):
            return self.fake("meet", value)
        if key == "displayName" and parent in ("organizer", "creator", "attendees"):
            return self.fake("person", value)
        if key == "mimeType":
            return value if MIME_RE.match(value) else "application/octet-stream"
        if key == "filename":
            return self.fake("name", value)
        if key in ("iCalUID", "conferenceId", "attachmentId"):
            return self.fake("id", value)
        return None

    # URLs -----------------------------------------------------------------

    def graph_url(self, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.hostname != GRAPH_HOST:
            return self.fake("link", value)
        segs = [self._segment(unquote(s)) for s in parts.path.split("/")]
        query: list[tuple[str, str]] = []
        for k, v in parse_qsl(parts.query, keep_blank_values=True):
            if k in QUERY_KEEP:
                query.append((k, v if QUERY_VALUE_RES[k].match(v) else "FAKE"))
            elif k in QUERY_TOKENS:
                query.append((k, self.fake("token", v)))
            elif k in QUERY_TIMES:
                query.append((k, self.timestamp(v) or "2026-01-05T00:00:00Z"))
            elif k.startswith("$"):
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

        def literal(raw: str) -> str:
            raw = unquote(raw)
            if raw in ENUMS["wellKnownName"]:
                out = raw
            elif EMAIL_RE.match(raw):
                out = self.fake("email", raw)
            else:
                out = self.fake("id", raw)
            return "'" + quote(out, safe="=") + "'"

        def token(m: re.Match[str]) -> str:
            t = m[0]
            if t in GRAPH_SEGMENTS or t in GRAPH_KEYS or t == "redacted":
                return t
            if re.fullmatch(r"(?:#?microsoft\.graph\.[A-Za-z]+|Collection)", t):
                return t
            return "redacted"

        pieces = re.split(r"('[^']*')", frag)
        out = "".join(
            literal(p[1:-1]) if i % 2 else re.sub(r"[^(),/']+", token, p)
            for i, p in enumerate(pieces)
        )
        return f"{base_out}#{out}"

    # leaves ---------------------------------------------------------------

    def leaf(self, value: str, path: tuple[str, ...]) -> str:
        key = path[-1] if path else ""
        parent = path[-2] if len(path) > 1 else ""
        if value == "":
            return value
        if self.google:
            out = self.google_leaf(value, key, parent)
            if out is not None:
                return out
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
            return value if value in NEUTRAL_TZ else "UTC"
        if key == "code" and parent in ("error", "innerError") and value in ERROR_CODES:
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

    def number(self, value: int | float, key: str) -> int | float:
        if SENSITIVE_NUM_RE.match(key):
            return type(value)(0)
        if key in NUMERIC_KEEP or key.endswith("Count"):
            return value
        return type(value)(0)  # fail closed

    def walk(self, obj: Any, path: tuple[str, ...] = ()) -> Any:
        if isinstance(obj, dict):
            out: dict[str, Any] = {}
            for k, v in obj.items():
                nk = self.key(str(k))
                if self.google and nk == "headers" and isinstance(v, list):
                    out[nk] = self.headers(v)
                elif self.google and nk == "body" and isinstance(v, dict) and "data" in v:
                    out[nk] = self.gbody(v, (*path, nk))
                else:
                    out[nk] = self.walk(v, (*path, nk))
            return out
        if isinstance(obj, list):
            return [self.walk(v, path) for v in obj]
        if isinstance(obj, str):
            return self.leaf(obj, path)
        if isinstance(obj, (int, float)) and not isinstance(obj, bool):
            return self.number(obj, path[-1] if path else "")
        return obj  # bool, None


def _is_google(payload: Any) -> bool:
    """A Gmail/Calendar payload: a Google-only key, or a ``calendar#`` kind."""
    if any(k in GOOGLE_MARKERS for k in _keys(payload)):
        return True
    return any(s.startswith("calendar#") for s in _strings(payload))


def _google_dates(obj: Any, key: str = "") -> Iterator[date]:
    """Dates hidden in ``internalDate`` (ms) and RFC 2822 ``Date`` header values."""
    if isinstance(obj, dict):
        if str(obj.get("name", "")).lower() == "date" and isinstance(obj.get("value"), str):
            with contextlib.suppress(TypeError, ValueError, IndexError):
                yield parsedate_to_datetime(obj["value"]).date()
        for k, v in obj.items():
            yield from _google_dates(v, str(k))
    elif isinstance(obj, list):
        for v in obj:
            yield from _google_dates(v, key)
    elif key == "internalDate" and isinstance(obj, str) and INTERNAL_DATE_RE.match(obj):
        with contextlib.suppress(OverflowError, OSError, ValueError):
            yield datetime.fromtimestamp(int(obj) / 1000, UTC).date()


def scrub(payload: Any) -> Any:
    """Return a scrubbed deep copy of a Graph or Google JSON payload (deterministic,
    idempotent)."""
    return Scrubber.for_payload(payload).walk(payload)


# --- guard --------------------------------------------------------------------------

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "contoso.com")
#: Google hosts: allowed only when every path segment is structural or a fake id.
GOOGLE_HOSTS = (
    "gmail.googleapis.com", "www.googleapis.com", "oauth2.googleapis.com",
    "accounts.google.com", "calendar.google.com", "meet.google.com",
)  # fmt: skip
ALLOWED_URL_HOSTS = (
    "example.com", "example.org", "example.net", GRAPH_HOST, "teams.microsoft.com",
    "login.microsoftonline.com", "www.microsoft.com", *GOOGLE_HOSTS,
)  # fmt: skip
GOOGLE_SEGMENTS = frozenset(
    {"gmail", "v1", "v2", "v3", "users", "me", "messages", "labels", "profile", "modify"}
    | {"threads", "calendar", "calendars", "primary", "events", "instances", "token"}
    | {"revoke", "o", "oauth2", "auth", "event", "batch"}
)
GOOGLE_URL_RE = re.compile(r"https?://([^/\s\"'<>?#]+)(/[^\s\"'<>?#]*)?", re.IGNORECASE)
#: Gmail message ids (16 lowercase hex); fakes start with ``f000000``. Nonce-shaped values
#: inside forged ``untrusted:`` tags (injection fixtures) are not ids.
GMAIL_ID_RE = re.compile(r"(?<![0-9A-Za-z])(?<!untrusted:)[0-9a-f]{16}(?![0-9A-Za-z])")
_DOT = r"[.\u3002\uff0e\uff61]"
EMAIL_ANY_RE = re.compile(rf"[\w.%+\-]+@([\w\-]+(?:{_DOT}[\w\-]+)+)")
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
#: Outlook-id charset runs (>= 20 chars) and long base64 runs; must start with FAKE.
ID_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9+/=_\-])[A-Za-z0-9+/_\-]{20,}={0,2}")
BASE64_RUN_RE = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{41,}={0,2}")
#: Teams thread suffixes are not email hosts.
TEAMS_THREAD_RE = re.compile(
    r"(https://teams\.microsoft\.com/[^\s\"'<>]*?)@thread\.(?:v2|skype)", re.IGNORECASE
)
DENYLIST_ENV = "HOOT_FIXTURE_DENYLIST"
LATLON_RE = re.compile(r"(?i)^(?:latitude|longitude|lat|lon|lng)$")


def normalise_host(host: str) -> str | None:
    """Casefold + IDNA (ToASCII per label); None when the host cannot be normalised."""
    host = host.rsplit("@", 1)[-1].split(":", 1)[0]
    labels = [lb for lb in re.split(_DOT, host.casefold()) if lb]
    try:
        return ".".join(encodings.idna.ToASCII(lb).decode("ascii") for lb in labels).lower()
    except UnicodeError:
        return None


def _host_allowed(host: str, allowed: Iterable[str]) -> bool:
    norm = normalise_host(host)
    if not norm:
        return False
    return any(norm == a or norm.endswith("." + a) for a in allowed)


def _id_like(token: str) -> bool:
    """A >=20-char Outlook-charset token that is not FAKE, a UUID or short words/path parts."""
    if token.startswith("FAKE") or UUID_RE.match(token):
        return False
    if not re.search(r"[0-9]|=$", token):
        return False  # words, paths, form-encoded text: not an id (no digit, no padding)
    return not all(len(p) <= 12 for p in re.split(r"[-/+_]", token.rstrip("=")))


def _google_segment_ok(seg: str) -> bool:
    if seg in ("", *GOOGLE_SEGMENTS) or seg in GMAIL_SYSTEM_LABELS:
        return True
    return any(FAKES[k].match(seg) for k in ("gid", "label", "event", "id", "ptoken"))


def _google_url_ok(host: str, path: str) -> bool:
    norm = normalise_host(host)
    if norm not in GOOGLE_HOSTS:
        return True  # not a Google host: the generic host rule decides
    return all(_google_segment_ok(unquote(seg)) for seg in path.split("/"))


def _drop_checked_google_path(m: re.Match[str]) -> str:
    if normalise_host(m[1]) in GOOGLE_HOSTS and _google_url_ok(m[1], m[2] or ""):
        return f"https://{m[1]}"
    return m[0]


def _gmail_id_leak(s: str) -> bool:
    return any(not m[0].startswith("f000000") for m in GMAIL_ID_RE.finditer(s))


def _scan_string(s: str, deny: list[str], found: list[str]) -> None:
    s = unquote(s)
    no_thread = TEAMS_THREAD_RE.sub(r"\1", s)
    for m in EMAIL_ANY_RE.finditer(no_thread):
        if not _host_allowed(m[1], ALLOWED_EMAIL_DOMAINS):
            found.append("email")
    if CONSUMER_DOMAIN_RE.search(s):
        found.append("consumer-domain")
    if any(rx.search(s) for rx in PHONE_RES):
        found.append("phone")
    for m in URL_RE.finditer(s):
        if not _host_allowed(m[1], ALLOWED_URL_HOSTS):
            found.append("url-host")
    for m in GOOGLE_URL_RE.finditer(s):
        if not _google_url_ok(m[1], m[2] or ""):
            found.append("google-path")
    if _gmail_id_leak(s):
        found.append("gmail-id")
    # Google API URLs whose path passed the fake-segment rule above are not id tokens.
    s = GOOGLE_URL_RE.sub(_drop_checked_google_path, s)
    if REAL_ID_RE.search(s):
        found.append("real-outlook-id")
    if any(_id_like(t) for t in ID_TOKEN_RE.findall(s)):
        found.append("id-shape")
    if any(not t.startswith("FAKE") for t in BASE64_RUN_RE.findall(s)):
        found.append("base64")
    low = s.casefold()
    if any(d in low for d in deny):
        found.append("denylist")


def _keys(obj: Any) -> Iterator[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def _leaves(obj: Any, key: str = "", parent: str = "") -> Iterator[tuple[str, str, str]]:
    """(string, key, parent key) for every string leaf and dict key in ``obj``."""
    if isinstance(obj, str):
        yield obj, key, parent
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k), "", ""
            yield from _leaves(v, str(k), key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _leaves(v, key, parent)


def _lorem_body(value: str) -> bool:
    """A Gmail ``body.data`` value that decodes to a scrubbed lorem text."""
    try:
        text = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8")
    except (binascii.Error, ValueError):
        return False
    return FAKES["lorem"].match(text) is not None


def find_personal_data(obj: Any, denylist: Iterable[str] = ()) -> list[str]:
    """Return finding *kinds* (never values) for data that looks personal."""
    deny = [d.casefold() for d in denylist if d.strip()]
    found: list[str] = []
    for raw, key, parent in _leaves(obj):
        if key == "data" and parent == "body":
            if not _lorem_body(raw):
                found.append("body-data")  # base64url bodies must decode to lorem
            continue
        _scan_string(raw, deny, found)
    for k in _keys(obj):
        if not key_allowed(k):
            found.append("key")
    for k, n in _numbers(obj):
        if LATLON_RE.match(k) and n != 0:
            found.append("lat-lon")
        if isinstance(n, int) and abs(n) >= 10**7:
            found.append("long-number")
    return found


def find_personal_data_text(text: str, denylist: Iterable[str] = ()) -> list[str]:
    """Guard for a non-JSON text file or source literal (strings only, no key/number rules)."""
    deny = [d.casefold() for d in denylist if d.strip()]
    found: list[str] = []
    _scan_string(text, deny, found)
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
        denylist = load_denylist()
    except (OSError, UnicodeDecodeError):
        denylist = []
    if not denylist:
        print(
            f"record_fixture: refusing, {DENYLIST_ENV} must name a non-empty local denylist file",
            file=sys.stderr,
        )
        return 4
    try:
        payload = json.load(sys.stdin)
    except (ValueError, UnicodeDecodeError):
        print("record_fixture: stdin is not valid JSON", file=sys.stderr)
        return 2
    try:
        out = scrub(payload)
        findings = find_personal_data(out, denylist)
        text = json.dumps(out, indent=2, ensure_ascii=False) + "\n"
    except Exception:  # never echo input values from a traceback
        print("record_fixture: internal error while scrubbing", file=sys.stderr)
        return 5
    if findings:
        print(f"record_fixture: refusing, {len(findings)} guard finding(s)", file=sys.stderr)
        return 3
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
