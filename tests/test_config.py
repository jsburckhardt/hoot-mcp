from __future__ import annotations

import dataclasses
import os

import pytest

from hoot.config import (
    Config,
    ConfigError,
    enabled_capabilities,
    load_config,
    required_scopes,
)

GUID = "0123abcd-4567-89ef-ABCD-0123456789ab"

_ALL_VARS = (
    "HOOT_ACCOUNT",
    "HOOT_CLIENT_ID",
    "HOOT_TIMEZONE",
    "HOOT_LOG_LEVEL",
    "HOOT_KEYRING_TIMEOUT",
    "HOOT_ALLOW_CALENDAR_WRITE",
)


def test_defaults() -> None:
    cfg = load_config({})
    assert cfg == Config()
    assert cfg.client_id is None
    assert cfg.timezone == "UTC"
    assert cfg.log_level == "WARNING"
    assert cfg.keyring_timeout == 5.0
    assert cfg.allow_calendar_write is False


def test_reads_os_environ_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [k for k in os.environ if k.startswith("HOOT_")]:
        monkeypatch.delenv(name)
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
    assert cfg.client_id == GUID.lower()
    assert cfg.require_client_id() == GUID.lower()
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
        ("HOOT_TIMEZONE", "Australia"),
        ("HOOT_LOG_LEVEL", "s3cr3t"),
        ("HOOT_KEYRING_TIMEOUT", "s3cr3t"),
        ("HOOT_KEYRING_TIMEOUT", "0.49"),
        ("HOOT_KEYRING_TIMEOUT", "60.01"),
        ("HOOT_KEYRING_TIMEOUT", "nan"),
        ("HOOT_KEYRING_TIMEOUT", "inf"),
        ("HOOT_KEYRING_TIMEOUT", "5e0"),
        ("HOOT_KEYRING_TIMEOUT", "+5"),
        ("HOOT_KEYRING_TIMEOUT", "\u0665"),
        ("HOOT_ALLOW_CALENDAR_WRITE", "yes"),
        ("HOOT_ALLOW_CALENDAR_WRITE", "1"),
        ("HOOT_ALLOW_CALENDAR_WRITE", "tr ue"),
    ],
)
def test_invalid_values_name_var_without_echo(var: str, secret: str) -> None:
    with pytest.raises(ConfigError) as info:
        load_config({var: secret})
    msg = str(info.value)
    assert var in msg
    assert secret not in msg
    assert "s3cr3t" not in msg
    _assert_no_leak(info.value, secret)


def _assert_no_leak(err: BaseException, secret: str) -> None:
    assert err.__cause__ is None
    exc: BaseException | None = err
    while exc is not None:
        assert secret not in repr(exc)
        assert secret not in str(exc)
        exc = exc.__context__ if not exc.__suppress_context__ else None
    assert err.__suppress_context__ or err.__context__ is None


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


def test_write_flag_inert_in_v1() -> None:
    cfg = load_config({"HOOT_ALLOW_CALENDAR_WRITE": "true"})
    assert cfg.allow_calendar_write is True
    caps = enabled_capabilities(cfg)
    assert "calendar.write" not in caps
    assert caps == {"mail.read", "calendar.read"}


def test_scopes_with_write_capability() -> None:
    caps = {"mail.read", "calendar.read", "calendar.write"}
    assert required_scopes(caps) == {
        "Mail.Read",
        "Calendars.Read",
        "Calendars.ReadWrite",
        "offline_access",
    }


def test_required_scopes_empty_and_unknown() -> None:
    assert required_scopes([]) == {"offline_access"}
    with pytest.raises(ConfigError, match="unknown capability") as info:
        required_scopes(["mail.s3cr3t"])
    _assert_no_leak(info.value, "mail.s3cr3t")


def test_client_id_trailing_newline_and_lowercased() -> None:
    assert load_config({"HOOT_CLIENT_ID": GUID + "\n"}).client_id == GUID.lower()


def test_require_client_id_no_leak() -> None:
    with pytest.raises(ConfigError) as info:
        load_config({}).require_client_id()
    _assert_no_leak(info.value, "s3cr3t")


def test_config_error_not_value_error() -> None:
    assert not issubclass(ConfigError, ValueError)
    assert issubclass(ConfigError, Exception)


# --- HOOT_ACCOUNT (#38) ------------------------------------------------------------------


def test_account_default_is_none() -> None:
    assert load_config({}).account is None
    assert load_config({"HOOT_ACCOUNT": ""}).account is None
    assert load_config({"HOOT_ACCOUNT": " work "}).account == "work"


@pytest.mark.parametrize("name", ["personal", "work", "a", "0-x", "a" * 40])
def test_account_valid(name: str) -> None:
    assert load_config({"HOOT_ACCOUNT": name}).account == name


@pytest.mark.parametrize("bad", ["Work", "wo rk", "a:b", "a/b", "../x", "-a", "a" * 41, "a.b"])
def test_account_invalid_not_echoed(bad: str) -> None:
    with pytest.raises(ConfigError) as exc:
        load_config({"HOOT_ACCOUNT": bad})
    assert "HOOT_ACCOUNT" in str(exc.value)
    if len(bad.strip()) > 3:
        assert bad.strip() not in str(exc.value)
    assert exc.value.__cause__ is None


def test_mail_mark_flag_parsing() -> None:
    assert load_config({}).allow_mail_mark is False
    assert load_config({"HOOT_ALLOW_MAIL_MARK": "TRUE"}).allow_mail_mark is True
    assert load_config({"HOOT_ALLOW_MAIL_MARK": "false"}).allow_mail_mark is False
    with pytest.raises(ConfigError, match="HOOT_ALLOW_MAIL_MARK") as info:
        load_config({"HOOT_ALLOW_MAIL_MARK": "yes-s3cr3t"})
    _assert_no_leak(info.value, "yes-s3cr3t")


def test_mail_mark_scopes_replace_mail_read() -> None:
    caps = enabled_capabilities(Config(allow_mail_mark=True))
    assert caps == {"mail.read", "calendar.read", "mail.mark"}
    assert required_scopes(caps) == {"Mail.ReadWrite", "Calendars.Read", "offline_access"}
    # Read-only config unchanged.
    assert required_scopes(enabled_capabilities(Config())) == {
        "Mail.Read",
        "Calendars.Read",
        "offline_access",
    }
    # Calendar write stays inert alongside the mail flag.
    both = Config(allow_mail_mark=True, allow_calendar_write=True)
    assert "calendar.write" not in enabled_capabilities(both)


# --- provider + Google (#42) ---------------------------------------------------------

G_ID = "123456789012-abcdefghijklmnop0123456789abcdef.apps.googleusercontent.com"
G_SECRET = "GOCSPX-FAKEsecretFAKEsecret0123"  # noqa: S105 - fake


def test_provider_default_microsoft() -> None:
    from hoot.config import PROVIDER_MICROSOFT

    cfg = load_config({})
    assert cfg.provider == PROVIDER_MICROSOFT == "microsoft"
    assert cfg.google_client_id is None and cfg.google_client_secret is None


@pytest.mark.parametrize("value", ["google", " Google ", "GOOGLE"])
def test_provider_google(value: str) -> None:
    assert load_config({"HOOT_PROVIDER": value}).provider == "google"


@pytest.mark.parametrize("value", ["gmail", "outlook", "google;rm"])
def test_provider_invalid_not_echoed(value: str) -> None:
    with pytest.raises(ConfigError) as exc:
        load_config({"HOOT_PROVIDER": value})
    assert "HOOT_PROVIDER" in str(exc.value) and value not in str(exc.value)


def test_provider_empty_is_default() -> None:
    assert load_config({"HOOT_PROVIDER": "  "}).provider == "microsoft"


def test_google_client_values() -> None:
    cfg = load_config(
        {
            "HOOT_PROVIDER": "google",
            "HOOT_GOOGLE_CLIENT_ID": f" {G_ID} ",
            "HOOT_GOOGLE_CLIENT_SECRET": G_SECRET,
        }
    )
    assert cfg.require_google() == (G_ID, G_SECRET)
    assert cfg.client_id is None  # Microsoft config unchanged / not required


@pytest.mark.parametrize(
    "value",
    [
        "abc",
        "123-abc.apps.googleusercontent.com.evil.example.com",
        "123-ABC.apps.googleusercontent.com",
        "123-a:b.apps.googleusercontent.com",
        "123-a/b.apps.googleusercontent.com",
        "x-abc.apps.googleusercontent.com",
    ],
)
def test_google_client_id_invalid_not_echoed(value: str) -> None:
    with pytest.raises(ConfigError) as exc:
        load_config({"HOOT_GOOGLE_CLIENT_ID": value})
    assert "HOOT_GOOGLE_CLIENT_ID" in str(exc.value) and value not in str(exc.value)


@pytest.mark.parametrize("value", ["short", "GOCSPX-has space", "GOCSPX-é" + "x" * 10, "x" * 129])
def test_google_secret_invalid_not_echoed(value: str) -> None:
    with pytest.raises(ConfigError) as exc:
        load_config({"HOOT_GOOGLE_CLIENT_SECRET": value})
    assert "HOOT_GOOGLE_CLIENT_SECRET" in str(exc.value) and value not in str(exc.value)


def test_google_secret_never_in_repr() -> None:
    cfg = load_config({"HOOT_GOOGLE_CLIENT_ID": G_ID, "HOOT_GOOGLE_CLIENT_SECRET": G_SECRET})
    assert G_SECRET not in repr(cfg) and G_SECRET not in str(cfg)
    assert G_ID in repr(cfg)


def test_google_require_missing() -> None:
    with pytest.raises(ConfigError, match="HOOT_GOOGLE_CLIENT_ID"):
        Config(provider="google").require_google()
    with pytest.raises(ConfigError, match="HOOT_GOOGLE_CLIENT_SECRET"):
        Config(provider="google", google_client_id=G_ID).require_google()


def test_google_scopes_read_only() -> None:
    from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_READONLY

    caps = enabled_capabilities(Config(provider="google"))
    assert required_scopes(caps, "google") == {GMAIL_READONLY, CALENDAR_EVENTS_READONLY}
    assert GMAIL_READONLY == "https://www.googleapis.com/auth/gmail.readonly"
    assert CALENDAR_EVENTS_READONLY == "https://www.googleapis.com/auth/calendar.events.readonly"


def test_google_scopes_mark_flag_uses_modify_instead_of_readonly() -> None:
    from hoot.config import (
        CALENDAR_EVENTS_READONLY,
        GMAIL_MODIFY,
        GMAIL_READONLY,
        capability_scopes,
    )

    caps = enabled_capabilities(Config(provider="google", allow_mail_mark=True))
    assert required_scopes(caps, "google") == {GMAIL_MODIFY, CALENDAR_EVENTS_READONLY}
    # capability_scopes (over-scope check) keeps both, no offline_access on Google
    assert capability_scopes(caps, "google") == {
        GMAIL_MODIFY,
        GMAIL_READONLY,
        CALENDAR_EVENTS_READONLY,
    }
    assert GMAIL_MODIFY == "https://www.googleapis.com/auth/gmail.modify"


def test_scopes_microsoft_default_unchanged() -> None:
    caps = enabled_capabilities(Config())
    assert required_scopes(caps) == required_scopes(caps, "microsoft")


def test_scopes_unknown_provider() -> None:
    with pytest.raises(ConfigError):
        required_scopes([], "yahoo")
