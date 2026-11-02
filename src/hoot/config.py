"""Typed runtime configuration loaded from environment variables.

See docs/architecture/core-components/CC-config.md. Error messages name the
offending variable but never echo its value.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENV_CLIENT_ID = "HOOT_CLIENT_ID"
ENV_TIMEZONE = "HOOT_TIMEZONE"
ENV_LOG_LEVEL = "HOOT_LOG_LEVEL"
ENV_KEYRING_TIMEOUT = "HOOT_KEYRING_TIMEOUT"
ENV_ALLOW_CALENDAR_WRITE = "HOOT_ALLOW_CALENDAR_WRITE"
ENV_ACCOUNT = "HOOT_ACCOUNT"
ENV_ALLOW_MAIL_MARK = "HOOT_ALLOW_MAIL_MARK"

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

# ADR-20261026-scope-capability-model
CAPABILITY_SCOPES: Mapping[str, str] = {
    CAP_MAIL_READ: "Mail.Read",
    CAP_CALENDAR_READ: "Calendars.Read",
    CAP_CALENDAR_WRITE: "Calendars.ReadWrite",
    CAP_MAIL_MARK: "Mail.ReadWrite",  # ADR-20261029-mail-mark: no narrower Graph scope
}
# A scope that includes another one: when both would be requested, only the broader
# one is (least privilege: one grant, not two). ``Mail.ReadWrite`` covers reading.
SCOPE_IMPLIES: Mapping[str, str] = {"Mail.ReadWrite": "Mail.Read"}
ALWAYS_SCOPES = frozenset({"offline_access"})

_GUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
# ADR-20261028-multi-account: lowercase, digits, '-'; no ':', '/', '.', spaces.
ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
ACCOUNT_RULE = "1-40 characters of a-z, 0-9 and '-', starting with a letter or digit"
_TIMEOUT_RE = re.compile(r"^[0-9]+(\.[0-9]+)?$")


class ConfigError(Exception):
    """Invalid or missing configuration. Messages never contain values."""


@dataclass(frozen=True, slots=True)
class Config:
    client_id: str | None = None
    timezone: str = DEFAULT_TIMEZONE
    log_level: str = DEFAULT_LOG_LEVEL
    keyring_timeout: float = DEFAULT_KEYRING_TIMEOUT
    allow_calendar_write: bool = False
    allow_mail_mark: bool = False
    account: str | None = None  # None = legacy/default keyring entry

    def require_client_id(self) -> str:
        if self.client_id is None:
            raise ConfigError(f"{ENV_CLIENT_ID} is not set")
        return self.client_id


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
    return Config(
        client_id=_parse_client_id(source),
        timezone=_parse_timezone(source),
        log_level=_parse_log_level(source),
        keyring_timeout=_parse_keyring_timeout(source),
        allow_calendar_write=_parse_flag(source, ENV_ALLOW_CALENDAR_WRITE),
        allow_mail_mark=_parse_flag(source, ENV_ALLOW_MAIL_MARK),
        account=_parse_account(source) if parse_account else None,
    )


def enabled_capabilities(config: Config) -> frozenset[str]:
    """Capabilities enabled: reads always; ``mail.mark`` iff ``HOOT_ALLOW_MAIL_MARK``.

    ADR-20261026-scope-capability-model rule 7: ``HOOT_ALLOW_CALENDAR_WRITE`` is
    parsed and kept on ``Config`` but is inert, so ``calendar.write`` is never
    enabled here. ``mail.mark`` is the first enabled write (ADR-20261029-mail-mark).
    """
    caps = {CAP_MAIL_READ, CAP_CALENDAR_READ}
    if config.allow_mail_mark:
        caps.add(CAP_MAIL_MARK)
    return frozenset(caps)


def capability_scopes(caps: Iterable[str]) -> frozenset[str]:
    """Every Graph scope of ``caps`` plus ``offline_access`` (no implication pruning).

    This is the set a grant may contain without being over-scoped.
    """
    scopes = set(ALWAYS_SCOPES)
    for cap in caps:
        try:
            scopes.add(CAPABILITY_SCOPES[cap])
        except KeyError:
            raise ConfigError("unknown capability requested") from None
    return frozenset(scopes)


def required_scopes(caps: Iterable[str]) -> frozenset[str]:
    """Scopes to request for ``caps``: ``capability_scopes`` minus implied ones.

    E.g. with ``mail.mark`` enabled, ``Mail.ReadWrite`` is requested instead of
    ``Mail.Read`` (never both).
    """
    scopes = set(capability_scopes(caps))
    for broad, narrow in SCOPE_IMPLIES.items():
        if broad in scopes:
            scopes.discard(narrow)
    return frozenset(scopes)
