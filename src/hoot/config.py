"""Typed runtime configuration loaded from environment variables.

See docs/architecture/core-components/CC-config.md. Error messages name the
offending variable but never echo its value.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENV_CLIENT_ID = "HOOT_CLIENT_ID"
ENV_TIMEZONE = "HOOT_TIMEZONE"
ENV_LOG_LEVEL = "HOOT_LOG_LEVEL"
ENV_KEYRING_TIMEOUT = "HOOT_KEYRING_TIMEOUT"
ENV_ALLOW_CALENDAR_WRITE = "HOOT_ALLOW_CALENDAR_WRITE"
ENV_ACCOUNT = "HOOT_ACCOUNT"
ENV_ALLOW_MAIL_MARK = "HOOT_ALLOW_MAIL_MARK"
ENV_ALLOW_MAIL_MOVE = "HOOT_ALLOW_MAIL_MOVE"
# `hoot status` judges scopes by the flags in ITS shell, not the MCP client's server env.
FLAGS_HINT = (
    f"if a capability flag ({ENV_ALLOW_MAIL_MARK}, {ENV_ALLOW_MAIL_MOVE}) is set only in the "
    "MCP client config, set it in this shell too before running `hoot status`."
)
ENV_MAIL_MOVE_FOLDERS = "HOOT_MAIL_MOVE_FOLDERS"
ENV_PROVIDER = "HOOT_PROVIDER"
ENV_GOOGLE_CLIENT_ID = "HOOT_GOOGLE_CLIENT_ID"
ENV_GOOGLE_CLIENT_SECRET = "HOOT_GOOGLE_CLIENT_SECRET"  # noqa: S105 - variable name
ENV_GOOGLE_CALENDARS = "HOOT_GOOGLE_CALENDARS"

PROVIDER_MICROSOFT = "microsoft"
PROVIDER_GOOGLE = "google"
PROVIDERS = frozenset({PROVIDER_MICROSOFT, PROVIDER_GOOGLE})

GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_MODIFY = "https://www.googleapis.com/auth/gmail.modify"
CALENDAR_EVENTS_READONLY = "https://www.googleapis.com/auth/calendar.events.readonly"
CALENDAR_EVENTS = "https://www.googleapis.com/auth/calendar.events"

LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
DEFAULT_TIMEZONE = "UTC"
DEFAULT_LOG_LEVEL = "WARNING"
DEFAULT_KEYRING_TIMEOUT = 5.0
KEYRING_TIMEOUT_MIN = 0.5
KEYRING_TIMEOUT_MAX = 60.0

CAP_MAIL_READ = "mail.read"
CAP_CALENDAR_READ = "calendar.read"
CAP_CALENDAR_WRITE = "calendar.write"
CAP_MAIL_MARK = "mail.mark"
CAP_MAIL_MOVE = "mail.move"

# ADR-20261026-scope-capability-model
CAPABILITY_SCOPES: Mapping[str, str] = {
    CAP_MAIL_READ: "Mail.Read",
    CAP_CALENDAR_READ: "Calendars.Read",
    CAP_CALENDAR_WRITE: "Calendars.ReadWrite",
    CAP_MAIL_MARK: "Mail.ReadWrite",  # ADR-20261029-mail-mark: no narrower Graph scope
    CAP_MAIL_MOVE: "Mail.ReadWrite",  # ADR-20261107-mail-move: same grant as mail.mark
}
# Capabilities whose Microsoft scope is ``Mail.ReadWrite`` (silent refresh and status
# treat them alike: without that grant they are off until re-consent).
MAIL_READWRITE_CAPS = frozenset({CAP_MAIL_MARK, CAP_MAIL_MOVE})
# A scope that includes another one: when both would be requested, only the broader
# one is (least privilege: one grant, not two). ``Mail.ReadWrite`` covers reading.
SCOPE_IMPLIES: Mapping[str, str] = {"Mail.ReadWrite": "Mail.Read"}
ALWAYS_SCOPES = frozenset({"offline_access"})

# ADR-20261102-google-provider: same capabilities, Google scopes. ``calendar.write``
# is never enabled (inert flag) but mapped so the table is total. ``mail.mark`` and
# ``mail.move`` share ``gmail.modify`` (ADR-20261107-mail-move, Amendments #60): no
# narrower Gmail scope can add/remove labels.
GOOGLE_CAPABILITY_SCOPES: Mapping[str, str] = {
    CAP_MAIL_READ: GMAIL_READONLY,
    CAP_CALENDAR_READ: CALENDAR_EVENTS_READONLY,
    CAP_CALENDAR_WRITE: CALENDAR_EVENTS,
    CAP_MAIL_MARK: GMAIL_MODIFY,  # D5: gmail.modify can also send mail
    CAP_MAIL_MOVE: GMAIL_MODIFY,  # #60: label move = add user label, remove INBOX
}
GOOGLE_SCOPE_IMPLIES: Mapping[str, str] = {GMAIL_MODIFY: GMAIL_READONLY}
GOOGLE_ALWAYS_SCOPES: frozenset[str] = frozenset()  # offline access is a URL parameter

_GUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
# ADR-20261028-multi-account: lowercase, digits, '-'; no ':', '/', '.', spaces.
ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
ACCOUNT_RULE = "1-40 characters of a-z, 0-9 and '-', starting with a letter or digit"
# Google installed-app client ids: "<digits>-<alnum>.apps.googleusercontent.com".
# No ':' or '/' can occur, so keyring names built from it cannot alias each other.
_GOOGLE_CLIENT_ID_RE = re.compile(r"^[0-9]{1,30}-[a-z0-9]{1,64}\.apps\.googleusercontent\.com$")
_GOOGLE_SECRET_RE = re.compile(r"^[A-Za-z0-9_\-]{8,128}$")
_TIMEOUT_RE = re.compile(r"^[0-9]+(\.[0-9]+)?$")

# Google calendar ids (ADR-20261102-google-provider, Amendments #55): letters, digits
# and ``@ . # _ - +``, starting with a letter or digit (so never ``.``/``..``); no
# ``/``, ``?``, ``%``, ``=``, ``,`` or whitespace. Percent-encoded once in URL paths.
# Unanchored on purpose: use ONLY with ``fullmatch`` (``match``/``search`` would accept
# a valid prefix followed by anything).
CALENDAR_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9@.#_+\-]{0,253}")
CALENDAR_ALIAS_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
DEFAULT_CALENDAR_ID = "primary"
MAX_CALENDARS = 10

# HOOT_MAIL_MOVE_FOLDERS (ADR-20261107-mail-move): folder display names, 1-64 chars of
# ASCII letters, digits, space, ``-``, ``_``, ``.``; no leading/trailing space (entries
# are stripped before matching, ``parse_move_folders``). Never a
# quote, so the OData literal built from it cannot break out (it is escaped anyway).
# Unanchored on purpose: use ONLY with ``fullmatch``.
MAIL_FOLDER_NAME_RE = re.compile(r"[A-Za-z0-9_.\-](?:[A-Za-z0-9 _.\-]{0,62}[A-Za-z0-9_.\-])?")
MAX_MOVE_FOLDERS = 10

_log = logging.getLogger(__name__)


class ConfigError(Exception):
    """Invalid or missing configuration. Messages never contain values."""


@dataclass(frozen=True, slots=True)
class CalendarRef:
    """One configured Google calendar: its id and an optional short alias."""

    id: str
    alias: str | None = None

    @property
    def label(self) -> str:
        """Name shown to the agent: the alias if set, else the id."""
        return self.alias if self.alias is not None else self.id


DEFAULT_CALENDARS: tuple[CalendarRef, ...] = (CalendarRef(DEFAULT_CALENDAR_ID),)


@dataclass(frozen=True, slots=True)
class Config:
    client_id: str | None = None
    timezone: str = DEFAULT_TIMEZONE
    log_level: str = DEFAULT_LOG_LEVEL
    keyring_timeout: float = DEFAULT_KEYRING_TIMEOUT
    allow_calendar_write: bool = False
    allow_mail_mark: bool = False
    allow_mail_move: bool = False
    # Destination allowlist for move_messages (HOOT_MAIL_MOVE_FOLDERS): Microsoft folder
    # names or Gmail user-label names.
    mail_move_folders: tuple[str, ...] = ()
    account: str | None = None  # None = legacy/default keyring entry
    provider: str = PROVIDER_MICROSOFT
    google_client_id: str | None = None
    # Not confidential for desktop apps (Google), but never shown (T14).
    google_client_secret: str | None = field(default=None, repr=False)
    # Google only (HOOT_GOOGLE_CALENDARS); ignored for Microsoft.
    google_calendars: tuple[CalendarRef, ...] = DEFAULT_CALENDARS

    def require_client_id(self) -> str:
        if self.client_id is None:
            raise ConfigError(f"{ENV_CLIENT_ID} is not set")
        return self.client_id

    def require_google(self) -> tuple[str, str]:
        """``(client_id, client_secret)`` for provider google, else ``ConfigError``."""
        if self.google_client_id is None:
            raise ConfigError(f"{ENV_GOOGLE_CLIENT_ID} is not set")
        if self.google_client_secret is None:
            raise ConfigError(f"{ENV_GOOGLE_CLIENT_SECRET} is not set")
        return self.google_client_id, self.google_client_secret


def _get(env: Mapping[str, str], name: str) -> str | None:
    raw = env.get(name)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _parse_client_id(env: Mapping[str, str]) -> str | None:
    value = _get(env, ENV_CLIENT_ID)
    if value is not None and not _GUID_RE.match(value):
        raise ConfigError(f"{ENV_CLIENT_ID} must be a GUID")
    return None if value is None else value.lower()


def validate_provider(value: str) -> str:
    """Return the lowercased provider name, else ``ConfigError`` (no echo)."""
    lowered = value.strip().lower()
    if lowered not in PROVIDERS:
        raise ConfigError(f"provider must be one of {', '.join(sorted(PROVIDERS))}")
    return lowered


def _parse_provider(env: Mapping[str, str]) -> str:
    value = _get(env, ENV_PROVIDER)
    if value is None:
        return PROVIDER_MICROSOFT
    try:
        return validate_provider(value)
    except ConfigError:
        raise ConfigError(f"{ENV_PROVIDER} must be one of {', '.join(sorted(PROVIDERS))}") from None


def _parse_google_client_id(env: Mapping[str, str]) -> str | None:
    value = _get(env, ENV_GOOGLE_CLIENT_ID)
    if value is not None and not _GOOGLE_CLIENT_ID_RE.fullmatch(value):
        raise ConfigError(
            f"{ENV_GOOGLE_CLIENT_ID} must look like <number>-<id>.apps.googleusercontent.com"
        )
    return value


def _parse_google_client_secret(env: Mapping[str, str]) -> str | None:
    value = _get(env, ENV_GOOGLE_CLIENT_SECRET)
    if value is not None and not _GOOGLE_SECRET_RE.fullmatch(value):
        raise ConfigError(f"{ENV_GOOGLE_CLIENT_SECRET} has an invalid format")
    return value


def parse_calendars(value: str) -> tuple[CalendarRef, ...]:
    """Parse ``HOOT_GOOGLE_CALENDARS``: comma-separated ``id`` or ``alias=id`` entries.

    At most :data:`MAX_CALENDARS`; aliases and ids must all be distinct (an alias may
    not equal any id, its own included, and may not be ``primary``). Errors name the
    variable and entry position, never a value.
    """
    entries = value.split(",")
    if len(entries) > MAX_CALENDARS:
        raise ConfigError(f"{ENV_GOOGLE_CALENDARS} allows at most {MAX_CALENDARS} calendars")
    refs: list[CalendarRef] = []
    names: set[str] = set()
    for pos, raw in enumerate(entries, start=1):
        entry = raw.strip()
        alias: str | None = None
        if "=" in entry:
            alias, entry = (part.strip() for part in entry.split("=", 1))
            if CALENDAR_ALIAS_RE.fullmatch(alias) is None:
                raise ConfigError(
                    f"{ENV_GOOGLE_CALENDARS} entry {pos}: alias must be 1-32 characters of "
                    "a-z, 0-9 and '-', starting with a letter or digit"
                )
            if alias == DEFAULT_CALENDAR_ID:
                # 'primary' is a calendar id; as an alias it would shadow the real one.
                raise ConfigError(
                    f"{ENV_GOOGLE_CALENDARS} entry {pos}: alias may not be '{DEFAULT_CALENDAR_ID}'"
                )
        if CALENDAR_ID_RE.fullmatch(entry) is None:
            raise ConfigError(
                f"{ENV_GOOGLE_CALENDARS} entry {pos}: calendar id must be 1-254 characters of "
                "letters, digits and @ . # _ - +, starting with a letter or digit"
            )
        for name in (alias, entry):
            if name is None:
                continue
            if name in names:
                raise ConfigError(
                    f"{ENV_GOOGLE_CALENDARS} entry {pos}: duplicate calendar id or alias"
                )
            names.add(name)
        refs.append(CalendarRef(entry, alias))
    return tuple(refs)


def _parse_calendars(env: Mapping[str, str], provider: str) -> tuple[CalendarRef, ...]:
    value = _get(env, ENV_GOOGLE_CALENDARS)
    if value is None:
        return DEFAULT_CALENDARS
    if provider != PROVIDER_GOOGLE:
        _log.warning("%s is set but ignored for provider %s", ENV_GOOGLE_CALENDARS, provider)
        return DEFAULT_CALENDARS
    return parse_calendars(value)


def parse_move_folders(value: str) -> tuple[str, ...]:
    """Parse ``HOOT_MAIL_MOVE_FOLDERS``: comma-separated folder display names.

    At most :data:`MAX_MOVE_FOLDERS`; each entry is stripped of surrounding whitespace
    (so ``"a, b"`` and ``" a ,b "`` both give ``("a", "b")``; every entry is treated the
    same, first/last included), then must match :data:`MAIL_FOLDER_NAME_RE` and be
    distinct case-insensitively. Errors name the variable and entry position, never a value.
    """
    entries = [entry.strip() for entry in value.split(",")]
    if len(entries) > MAX_MOVE_FOLDERS:
        raise ConfigError(f"{ENV_MAIL_MOVE_FOLDERS} allows at most {MAX_MOVE_FOLDERS} folders")
    seen: set[str] = set()
    for pos, entry in enumerate(entries, start=1):
        if MAIL_FOLDER_NAME_RE.fullmatch(entry) is None:
            raise ConfigError(
                f"{ENV_MAIL_MOVE_FOLDERS} entry {pos}: folder name must be 1-64 characters of "
                "letters, digits, space, '-', '_' and '.', with no leading or trailing space"
            )
        key = entry.casefold()
        if key in seen:
            raise ConfigError(f"{ENV_MAIL_MOVE_FOLDERS} entry {pos}: duplicate folder name")
        seen.add(key)
    return tuple(entries)


def _parse_move_folders(env: Mapping[str, str]) -> tuple[str, ...]:
    value = _get(env, ENV_MAIL_MOVE_FOLDERS)
    if value is None:
        return ()
    return parse_move_folders(value)  # Microsoft folder or Gmail user-label names (#60)


def _parse_timezone(env: Mapping[str, str]) -> str:
    value = _get(env, ENV_TIMEZONE)
    if value is None:
        return DEFAULT_TIMEZONE
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ConfigError(f"{ENV_TIMEZONE} must be an IANA time zone name") from None
    return value


def _parse_log_level(env: Mapping[str, str]) -> str:
    value = _get(env, ENV_LOG_LEVEL)
    if value is None:
        return DEFAULT_LOG_LEVEL
    level = value.upper()
    if level not in LOG_LEVELS:
        raise ConfigError(f"{ENV_LOG_LEVEL} must be one of {', '.join(sorted(LOG_LEVELS))}")
    return level


def _parse_keyring_timeout(env: Mapping[str, str]) -> float:
    value = _get(env, ENV_KEYRING_TIMEOUT)
    if value is None:
        return DEFAULT_KEYRING_TIMEOUT
    msg = (
        f"{ENV_KEYRING_TIMEOUT} must be a number of seconds between "
        f"{KEYRING_TIMEOUT_MIN} and {KEYRING_TIMEOUT_MAX}"
    )
    # Strict decimal syntax first: rejects nan/inf/exponents/signs before float().
    if not _TIMEOUT_RE.fullmatch(value):
        raise ConfigError(msg)
    seconds = float(value)
    if not (KEYRING_TIMEOUT_MIN <= seconds <= KEYRING_TIMEOUT_MAX):
        raise ConfigError(msg)
    return seconds


def validate_account(value: str) -> str:
    """Return ``value`` if it is a valid account name, else ``ConfigError`` (no echo)."""
    if ACCOUNT_RE.fullmatch(value) is None:
        raise ConfigError(f"account name must be {ACCOUNT_RULE}")
    return value


def _parse_account(env: Mapping[str, str]) -> str | None:
    value = _get(env, ENV_ACCOUNT)  # surrounding whitespace stripped like every var
    if value is None:
        return None
    if ACCOUNT_RE.fullmatch(value) is None:  # no lowercasing: exact names only
        raise ConfigError(f"{ENV_ACCOUNT} must be {ACCOUNT_RULE}")
    return value


def _parse_flag(env: Mapping[str, str], name: str) -> bool:
    value = _get(env, name)
    if value is None:
        return False
    lowered = value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise ConfigError(f"{name} must be 'true' or 'false'")


def load_config(env: Mapping[str, str] | None = None, *, parse_account: bool = True) -> Config:
    """Load and validate configuration from ``env`` (default: ``os.environ``).

    ``parse_account=False`` ignores ``HOOT_ACCOUNT`` entirely (``account=None``):
    only ``serve`` is bound by it, so a malformed value must not break
    ``login``/``logout``/``status``.
    """
    source: Mapping[str, str] = os.environ if env is None else env
    provider = _parse_provider(source)
    return Config(
        client_id=_parse_client_id(source),
        timezone=_parse_timezone(source),
        log_level=_parse_log_level(source),
        keyring_timeout=_parse_keyring_timeout(source),
        allow_calendar_write=_parse_flag(source, ENV_ALLOW_CALENDAR_WRITE),
        allow_mail_mark=_parse_flag(source, ENV_ALLOW_MAIL_MARK),
        allow_mail_move=_parse_flag(source, ENV_ALLOW_MAIL_MOVE),
        mail_move_folders=_parse_move_folders(source),
        account=_parse_account(source) if parse_account else None,
        provider=provider,
        google_client_id=_parse_google_client_id(source),
        google_client_secret=_parse_google_client_secret(source),
        google_calendars=_parse_calendars(source, provider),
    )


def enabled_capabilities(config: Config) -> frozenset[str]:
    """Capabilities enabled: reads always; ``mail.mark`` iff ``HOOT_ALLOW_MAIL_MARK``;
    ``mail.move`` iff ``HOOT_ALLOW_MAIL_MOVE`` AND a non-empty ``HOOT_MAIL_MOVE_FOLDERS``
    (ADR-20261107-mail-move; Gmail user labels since #60).

    ADR-20261026-scope-capability-model rule 7: ``HOOT_ALLOW_CALENDAR_WRITE`` is
    parsed and kept on ``Config`` but is inert, so ``calendar.write`` is never
    enabled here. ``mail.mark`` is the first enabled write (ADR-20261029-mail-mark).
    """
    caps = {CAP_MAIL_READ, CAP_CALENDAR_READ}
    if config.allow_mail_mark:
        caps.add(CAP_MAIL_MARK)
    if config.allow_mail_move and config.mail_move_folders:
        caps.add(CAP_MAIL_MOVE)
    return frozenset(caps)


def _provider_tables(
    provider: str,
) -> tuple[Mapping[str, str], Mapping[str, str], frozenset[str]]:
    if provider == PROVIDER_MICROSOFT:
        return CAPABILITY_SCOPES, SCOPE_IMPLIES, ALWAYS_SCOPES
    if provider == PROVIDER_GOOGLE:
        return GOOGLE_CAPABILITY_SCOPES, GOOGLE_SCOPE_IMPLIES, GOOGLE_ALWAYS_SCOPES
    raise ConfigError("unknown provider")


def capability_scopes(caps: Iterable[str], provider: str = PROVIDER_MICROSOFT) -> frozenset[str]:
    """Every scope of ``caps`` for ``provider`` (plus ``offline_access`` on Microsoft).

    No implication pruning: this is the set a grant may contain without being over-scoped.
    """
    table, _, always = _provider_tables(provider)
    scopes = set(always)
    for cap in caps:
        try:
            scopes.add(table[cap])
        except KeyError:
            raise ConfigError("unknown capability requested") from None
    return frozenset(scopes)


def required_scopes(caps: Iterable[str], provider: str = PROVIDER_MICROSOFT) -> frozenset[str]:
    """Scopes to request for ``caps``: ``capability_scopes`` minus implied ones.

    E.g. with ``mail.mark`` enabled, ``Mail.ReadWrite`` (Google: ``gmail.modify``)
    is requested instead of ``Mail.Read`` (``gmail.readonly``), never both.
    """
    _, implies, _ = _provider_tables(provider)
    scopes = set(capability_scopes(caps, provider))
    for broad, narrow in implies.items():
        if broad in scopes:
            scopes.discard(narrow)
    return frozenset(scopes)
