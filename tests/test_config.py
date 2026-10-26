from __future__ import annotations

import dataclasses

import pytest

from hoot.config import (
    Config,
    ConfigError,
    enabled_capabilities,
    load_config,
    required_scopes,
)

GUID = "0123abcd-4567-89ef-ABCD-0123456789ab"


def test_defaults() -> None:
    cfg = load_config({})
    assert cfg == Config()
    assert cfg.client_id is None
    assert cfg.timezone == "UTC"
    assert cfg.log_level == "WARNING"
    assert cfg.keyring_timeout == 5.0
    assert cfg.allow_calendar_write is False


def test_reads_os_environ_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOOT_LOG_LEVEL", "debug")
    assert load_config().log_level == "DEBUG"


def test_full_valid_env() -> None:
    cfg = load_config(
        {
            "HOOT_CLIENT_ID": f"  {GUID} ",
            "HOOT_TIMEZONE": "Australia/Sydney",
            "HOOT_LOG_LEVEL": "info",
            "HOOT_KEYRING_TIMEOUT": "0.5",
            "HOOT_ALLOW_CALENDAR_WRITE": "TRUE",
        }
    )
    assert cfg.client_id == GUID
    assert cfg.require_client_id() == GUID
    assert cfg.timezone == "Australia/Sydney"
    assert cfg.log_level == "INFO"
    assert cfg.keyring_timeout == 0.5
    assert cfg.allow_calendar_write is True


def test_immutable() -> None:
    cfg = load_config({})
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.log_level = "DEBUG"  # type: ignore[misc]


def test_empty_values_use_defaults() -> None:
    cfg = load_config({k: "  " for k in _ALL_VARS})
    assert cfg == Config()


_ALL_VARS = (
    "HOOT_CLIENT_ID",
    "HOOT_TIMEZONE",
    "HOOT_LOG_LEVEL",
    "HOOT_KEYRING_TIMEOUT",
    "HOOT_ALLOW_CALENDAR_WRITE",
)


def test_require_client_id_missing() -> None:
    with pytest.raises(ConfigError, match="HOOT_CLIENT_ID is not set"):
        load_config({}).require_client_id()


@pytest.mark.parametrize(
    ("var", "secret"),
    [
        ("HOOT_CLIENT_ID", "not-a-guid-s3cr3t"),
        ("HOOT_CLIENT_ID", GUID + "0"),
        ("HOOT_TIMEZONE", "Mars/s3cr3t"),
        ("HOOT_TIMEZONE", "../s3cr3t"),
        ("HOOT_LOG_LEVEL", "s3cr3t"),
        ("HOOT_KEYRING_TIMEOUT", "s3cr3t"),
        ("HOOT_KEYRING_TIMEOUT", "0.49"),
        ("HOOT_KEYRING_TIMEOUT", "60.01"),
        ("HOOT_KEYRING_TIMEOUT", "nan"),
        ("HOOT_ALLOW_CALENDAR_WRITE", "yes"),
        ("HOOT_ALLOW_CALENDAR_WRITE", "1"),
    ],
)
def test_invalid_values_name_var_without_echo(var: str, secret: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_config({var: secret})
    msg = str(info.value)
    assert var in msg
    assert secret not in msg
    assert "s3cr3t" not in msg


@pytest.mark.parametrize("value", ["0.5", "60", "5"])
def test_keyring_timeout_bounds(value: str) -> None:
    assert load_config({"HOOT_KEYRING_TIMEOUT": value}).keyring_timeout == float(value)


@pytest.mark.parametrize(("value", "expected"), [("False", False), ("tRuE", True)])
def test_flag_case_insensitive(value: str, expected: bool) -> None:
    cfg = load_config({"HOOT_ALLOW_CALENDAR_WRITE": value})
    assert cfg.allow_calendar_write is expected


def test_capabilities_and_scopes_read_only() -> None:
    caps = enabled_capabilities(Config())
    assert caps == {"mail.read", "calendar.read"}
    assert required_scopes(caps) == {"Mail.Read", "Calendars.Read", "offline_access"}


def test_capabilities_and_scopes_with_write() -> None:
    caps = enabled_capabilities(Config(allow_calendar_write=True))
    assert caps == {"mail.read", "calendar.read", "calendar.write"}
    assert required_scopes(caps) == {
        "Mail.Read",
        "Calendars.Read",
        "Calendars.ReadWrite",
        "offline_access",
    }


def test_required_scopes_empty_and_unknown() -> None:
    assert required_scopes([]) == {"offline_access"}
    with pytest.raises(ConfigError, match="unknown capability"):
        required_scopes(["mail.send"])
