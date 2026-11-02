from __future__ import annotations

import io
import logging

import pytest

from hoot.logging import QUIET_LOGGERS, RedactionFilter, redact, setup_logging

JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjMifQ.abc_DEF-123"


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Authorization: Bearer abc.def-ghi", "abc.def-ghi"),
        ("{'Authorization': 'Basic dXNlcjpwYXNz'}", "dXNlcjpwYXNz"),
        ("token is bearer XYZ123secret", "XYZ123secret"),
        (f"jwt {JWT} end", JWT),
        ("https://x/cb?code=M.R3_BAY.abc&state=1", "M.R3_BAY.abc"),
        ("access_token=tok123&x=1", "tok123"),
        ('{"refresh_token": "rt-456"}', "rt-456"),
        ("refresh_token='rt-789'", "rt-789"),
        ('{"code": "M.C507_abc"}', "M.C507_abc"),
        ("grant_type=authorization_code&code=OAQABAAIA&x=1", "OAQABAAIA"),
        ("client_secret=s3cr3t&x", "s3cr3t"),
        ('{"client_info": "eyJ1aWQiOiJ4In0"}', "eyJ1aWQiOiJ4In0"),
        ("session_state=abc-def", "abc-def"),
        ("Authorization: Basic dXNl cjpwYXNz, more", "cjpwYXNz, more"),
    ],
)
def test_redact(text: str, secret: str) -> None:
    out = redact(text)
    assert secret not in out
    assert "[REDACTED]" in out


@pytest.mark.parametrize(
    "text",
    [
        "encode the zipcode: 2000",
        "error code: 404",
        "status code=500",
        "postcode=2000",
        "graph error code=throttled",
    ],
)
def test_redact_leaves_plain_text(text: str) -> None:
    assert redact(text) == text


def test_filter_redacts_args_and_exceptions() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactionFilter())
    log = logging.getLogger("hoot.test.redact")
    log.addHandler(handler)
    log.propagate = False
    try:
        log.warning("header %s", f"Bearer {JWT}")
        try:
            raise ValueError(f"failed with access_token={JWT}")
        except ValueError:
            log.exception("boom")
    finally:
        log.removeHandler(handler)
    out = stream.getvalue()
    assert JWT not in out
    assert "ValueError" in out


def _restore(before: tuple[list[logging.Handler], int, int, dict[str, int]]) -> None:
    root = logging.getLogger()
    root.handlers[:] = before[0]
    root.setLevel(before[1])
    logging.getLogger("hoot").setLevel(before[2])
    for name, level in before[3].items():
        logging.getLogger(name).setLevel(level)


def _snapshot() -> tuple[list[logging.Handler], int, int, dict[str, int]]:
    root = logging.getLogger()
    return (
        list(root.handlers),
        root.level,
        logging.getLogger("hoot").level,
        {n: logging.getLogger(n).level for n in QUIET_LOGGERS},
    )


def test_setup_logging_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOOT_LOG_LEVEL", "DEBUG")
    root = logging.getLogger()
    before = _snapshot()
    try:
        handler = setup_logging()
        assert root.level == logging.WARNING
        assert logging.getLogger("hoot").level == logging.DEBUG
        assert set(QUIET_LOGGERS) >= {"httpx2", "httpcore2", "msal", "mcp", "asyncio"}
        for name in QUIET_LOGGERS:
            assert logging.getLogger(name).level == logging.WARNING
        for h in root.handlers:
            assert any(isinstance(f, RedactionFilter) for f in h.filters)
        handler2 = setup_logging("bogus")
        assert handler not in root.handlers and handler2 in root.handlers
        assert logging.getLogger("hoot").level == logging.WARNING
        assert sum(isinstance(f, RedactionFilter) for f in handler2.filters) == 1
    finally:
        _restore(before)


def test_actual_handler_stream_is_redacted() -> None:
    before = _snapshot()
    stream = io.StringIO()
    preexisting = logging.StreamHandler(io.StringIO())
    logging.getLogger().addHandler(preexisting)
    try:
        handler = setup_logging("DEBUG")
        assert isinstance(handler, logging.StreamHandler)
        handler.setStream(stream)
        log = logging.getLogger("hoot.test.stream")
        log.debug("token %s", f"Bearer {JWT}")
        log.info("callback https://x/cb?code=SECRETCODE&state=1")
        logging.getLogger("thirdparty").warning("access_token=%s", "tp-secret")
        logging.getLogger("httpx2").info("GET https://x?code=NOPE")  # quiet: dropped
        try:
            raise RuntimeError(f"refresh_token={JWT}")
        except RuntimeError:
            log.exception("failure")
        out = stream.getvalue()
        assert any(isinstance(f, RedactionFilter) for f in preexisting.filters)
    finally:
        _restore(before)
    assert JWT not in out
    assert "SECRETCODE" not in out and "tp-secret" not in out
    assert "NOPE" not in out
    assert out.count("[REDACTED]") >= 4
    assert "hoot.test.stream" in out and "RuntimeError" in out


# --- Google token shapes (#42) -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("token ya29.a0AfB_FAKE-token.x end", "ya29.a0AfB_FAKE-token.x"),
        ("refresh 1//0gFAKE-refresh_token end", "1//0gFAKE-refresh_token"),
        ("secret GOCSPX-FAKEsecret_123 end", "GOCSPX-FAKEsecret_123"),
        ("pasted 4/0AFAKEcode-123 end", "4/0AFAKEcode-123"),
        ("code_verifier=FAKEverifier-abc&x=1", "FAKEverifier-abc"),
        ("token=FAKErevoke123", "FAKErevoke123"),
        ('{"token": "FAKEjsontok"}', "FAKEjsontok"),
        ("http://127.0.0.1:5555/?state=s&code=4/0FAKE&scope=x", "4/0FAKE"),
        ("pasted 4/1AFAKEcode-456 end", "1AFAKEcode-456"),  # not only 4/0
        ("encoded 4%2F0AFAKEcode-789 end", "0AFAKEcode-789"),
        ("encoded 4%2f0AFAKEcode-lower end", "0AFAKEcode-lower"),
        ("redirect /?state=s&code=4%2F0AFAKEq&scope=x", "0AFAKEq"),
        ("refresh 1%2F%2F0gFAKE-encoded end", "0gFAKE-encoded"),
        ("refresh 1%2f%2f0gFAKE-lower end", "0gFAKE-lower"),
    ],
)
def test_redact_google(text: str, secret: str) -> None:
    out = redact(text)
    assert secret not in out
    assert "[REDACTED]" in out


@pytest.mark.parametrize(
    "text",
    [
        "pageToken=abc",
        "nextPageToken: xyz",
        "https://www.googleapis.com/auth/gmail.readonly",
        "due 4/12 and 14/2026",
        "ratio 1/2",
    ],
)
def test_redact_google_leaves_plain(text: str) -> None:
    assert redact(text) == text
