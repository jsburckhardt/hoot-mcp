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

LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
DEFAULT_TIMEZONE = "UTC"
DEFAULT_LOG_LEVEL = "WARNING"
DEFAULT_KEYRING_TIMEOUT = 5.0
KEYRING_TIMEOUT_MIN = 0.5
KEYRING_TIMEOUT_MAX = 60.0

CAP_MAIL_READ = "mail.read"
CAP_CALENDAR_READ = "calendar.read"
CAP_CALENDAR_WRITE = "calendar.write"

# ADR-20261026-scope-capability-model
CAPABILITY_SCOPES: Mapping[str, str] = {
    CAP_MAIL_READ: "Mail.Read",
    CAP_CALENDAR_READ: "Calendars.Read",
    CAP_CALENDAR_WRITE: "Calendars.ReadWrite",
}
ALWAYS_SCOPES = frozenset({"offline_access"})

_GUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class ConfigError(ValueError):
    """Invalid or missing configuration. Messages never contain values."""


@dataclass(frozen=True, slots=True)
class Config:
    client_id: str | None = None
    timezone: str = DEFAULT_TIMEZONE
    log_level: str = DEFAULT_LOG_LEVEL
    keyring_timeout: float = DEFAULT_KEYRING_TIMEOUT
    allow_calendar_write: bool = False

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
    return value


def _parse_timezone(env: Mapping[str, str]) -> str:
    value = _get(env, ENV_TIMEZONE)
    if value is None:
        return DEFAULT_TIMEZONE
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"{ENV_TIMEZONE} must be an IANA time zone name") from exc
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
    try:
        seconds = float(value)
    except ValueError:
        raise ConfigError(msg) from None
    # NaN fails both comparisons, so it is rejected too.
    if not (KEYRING_TIMEOUT_MIN <= seconds <= KEYRING_TIMEOUT_MAX):
        raise ConfigError(msg)
    return seconds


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


def load_config(env: Mapping[str, str] | None = None) -> Config:
    """Load and validate configuration from ``env`` (default: ``os.environ``)."""
    source: Mapping[str, str] = os.environ if env is None else env
    return Config(
        client_id=_parse_client_id(source),
        timezone=_parse_timezone(source),
        log_level=_parse_log_level(source),
        keyring_timeout=_parse_keyring_timeout(source),
        allow_calendar_write=_parse_flag(source, ENV_ALLOW_CALENDAR_WRITE),
    )


def enabled_capabilities(config: Config) -> frozenset[str]:
    caps = {CAP_MAIL_READ, CAP_CALENDAR_READ}
    if config.allow_calendar_write:
        caps.add(CAP_CALENDAR_WRITE)
    return frozenset(caps)


def required_scopes(caps: Iterable[str]) -> frozenset[str]:
    """Union of Graph scopes for ``caps`` plus ``offline_access``."""
    scopes = set(ALWAYS_SCOPES)
    for cap in caps:
        try:
            scopes.add(CAPABILITY_SCOPES[cap])
        except KeyError:
            raise ConfigError(f"unknown capability: {cap}") from None
    return frozenset(scopes)
