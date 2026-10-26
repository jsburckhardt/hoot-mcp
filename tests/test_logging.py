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
    ],
)
def test_redact(text: str, secret: str) -> None:
    out = redact(text)
    assert secret not in out
    assert "[REDACTED]" in out


def test_redact_leaves_plain_text() -> None:
    assert redact("encode the zipcode: 2000") == "encode the zipcode: 2000"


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


def test_setup_logging_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOOT_LOG_LEVEL", "DEBUG")
    root = logging.getLogger()
    before = (list(root.handlers), root.level)
    handler = setup_logging()
    try:
        assert root.level == logging.DEBUG
        assert any(isinstance(f, RedactionFilter) for f in handler.filters)
        assert getattr(handler, "stream", None) is not None
        for name in QUIET_LOGGERS:
            assert logging.getLogger(name).level == logging.WARNING
        # idempotent: re-running replaces our handler
        handler2 = setup_logging("bogus")
        assert handler not in root.handlers and handler2 in root.handlers
        assert root.level == logging.WARNING
        root.removeHandler(handler2)
    finally:
        root.handlers[:] = before[0]
        root.setLevel(before[1])
