"""Google login: PKCE/state, loopback + paste, token exchange, --expect, logout + revoke."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import threading
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

import hoot.auth as auth
import hoot.auth.store as store
import hoot.google.oauth as oauth
from hoot.auth.errors import AuthError
from hoot.config import CALENDAR_EVENTS_READONLY, GMAIL_MODIFY, GMAIL_READONLY, Config

from .fakes import (
    ACCESS,
    AUTH_CODE,
    EMAIL,
    G_CLIENT_ID,
    G_SECRET,
    KEY,
    MODIFY_SCOPE,
    REFRESH,
    SECRETS,
    FakeGoogle,
    MemoryKeyring,
    PromptCapture,
    entry,
    gconfig,
    http_get,
    no_paste,
    url_params,
)

SERVICE = "hoot-mcp"
MS_CLIENT = "00000000-0000-0000-0000-000000000001"


# --- pure helpers --------------------------------------------------------------------


def test_pkce_pair_is_rfc7636_s256() -> None:
    verifier, challenge = oauth.pkce_pair()
    assert 43 <= len(verifier) <= 128 and len(verifier) == 86
    assert set(verifier) <= set(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
    )
    digest = hashlib.sha256(verifier.encode()).digest()
    assert challenge == base64.urlsafe_b64encode(digest).decode().rstrip("=")
    assert oauth.pkce_pair()[0] != verifier


def test_state_is_256_bit_random() -> None:
    state = oauth.new_state()
    assert len(base64.urlsafe_b64decode(state + "=" * (-len(state) % 4))) == 32
    assert oauth.new_state() != state


def test_build_auth_url() -> None:
    url = oauth.build_auth_url(
        G_CLIENT_ID,
        "http://127.0.0.1:5555/",
        [GMAIL_READONLY, CALENDAR_EVENTS_READONLY],
        "st",
        "ch",
    )
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert url_params(url) == {
        "client_id": G_CLIENT_ID,
        "redirect_uri": "http://127.0.0.1:5555/",
        "response_type": "code",
        "scope": f"{GMAIL_READONLY} {CALENDAR_EVENTS_READONLY}",
        "code_challenge": "ch",
        "code_challenge_method": "S256",
        "state": "st",
        "access_type": "offline",
        "prompt": "consent",
    }


def test_request_scopes_per_flag() -> None:
    assert oauth.request_scopes(gconfig()) == sorted([CALENDAR_EVENTS_READONLY, GMAIL_READONLY])
    assert oauth.request_scopes(gconfig(allow_mail_mark=True)) == sorted(
        [CALENDAR_EVENTS_READONLY, GMAIL_MODIFY]
    )
    assert auth.request_scopes(gconfig()) == oauth.request_scopes(gconfig())


REDIRECT = "http://127.0.0.1:5555/"


def test_parse_redirect_ok() -> None:
    url = f"{REDIRECT}?state=st&code={AUTH_CODE}&scope=x%20y&authuser=0&prompt=consent"
    assert oauth.parse_redirect(url, REDIRECT, "st") == AUTH_CODE


@pytest.mark.parametrize(
    "url",
    [
        f"{REDIRECT}?state=forged&code=c",  # state mismatch
        f"{REDIRECT}?code=c",  # no state
        f"{REDIRECT}?state=st&state=st&code=c",  # duplicate state
        f"{REDIRECT}?state=st&code=c&code=d",  # duplicate code
        f"{REDIRECT}?state=st&code=c&error=x",  # code and error
        f"{REDIRECT}?state=st&error=access_denied",  # error
        f"{REDIRECT}?state=st",  # neither
        f"{REDIRECT}?state=st&code=",  # empty code
        f"{REDIRECT}?state=st&code=a%20b",  # bad code chars
        "http://localhost:5555/?state=st&code=c",  # wrong host
        "http://127.0.0.2:5555/?state=st&code=c",
        "http://127.0.0.1:5556/?state=st&code=c",  # wrong port
        "http://127.0.0.1/?state=st&code=c",  # no port
        "https://127.0.0.1:5555/?state=st&code=c",  # wrong scheme
        "http://127.0.0.1:5555/cb?state=st&code=c",  # wrong path
        "http://127.0.0.1:5555?state=st&code=c",  # empty path
        "http://u:p@127.0.0.1:5555/?state=st&code=c",  # userinfo
        f"{REDIRECT}?state=st&code=c#frag",
        f"{REDIRECT}?state=st&code=c&&bad",  # malformed query
        "not a url",
        "",
    ],
)
def test_parse_redirect_rejects(url: str) -> None:
    with pytest.raises(AuthError) as exc:
        oauth.parse_redirect(url, REDIRECT, "st")
    assert exc.value.code == "login_failed"
    assert "access_denied" not in str(exc.value)
    assert exc.value.__cause__ is None


# --- guarded transport ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "url", "form"),
    [
        ("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages", None),
        ("GET", oauth.PROFILE_URL + "?x=1", None),
        ("POST", oauth.PROFILE_URL, {"a": "b"}),
        ("DELETE", oauth.TOKEN_URL, None),
        ("POST", "https://accounts.google.com/o/oauth2/v2/auth", {"token": "t"}),
        ("POST", oauth.TOKEN_URL, {"grant_type": "password", "username": "u"}),
        ("POST", oauth.TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": "r"}),
        (
            "POST",
            oauth.TOKEN_URL,
            {
                "grant_type": "refresh_token",
                "refresh_token": "r",
                "client_id": "c",
                "client_secret": "s",
                "scope": "x",
            },
        ),
        ("POST", oauth.REVOKE_URL, {"token": "t", "x": "y"}),
        ("POST", "http://oauth2.googleapis.com/revoke", {"token": "t"}),
    ],
)
def test_guard_blocks_everything_else(
    google: FakeGoogle, method: str, url: str, form: dict[str, str] | None
) -> None:
    async def main() -> None:
        async with oauth._client() as http:
            content = None if form is None else "&".join(f"{k}={v}" for k, v in form.items())
            await http.request(method, url, content=content)

    with pytest.raises(AuthError) as exc:
        asyncio.run(main())
    assert exc.value.code == "auth_failed"
    assert google.requests == []  # never reached the transport


def test_guard_rejects_duplicate_form_keys(google: FakeGoogle) -> None:
    async def main() -> None:
        async with oauth._client() as http:
            await http.post(oauth.REVOKE_URL, content=b"token=a&token=b")

    with pytest.raises(AuthError):
        asyncio.run(main())
    assert google.requests == []


# --- login ---------------------------------------------------------------------------


def _visit(prompt: PromptCapture, *, state: str | None = None, code: str = AUTH_CODE) -> None:
    """Act as the browser: follow the redirect to the loopback listener."""

    def run() -> None:
        assert prompt.ready.wait(10)
        st = prompt.params["state"] if state is None else state
        http_get(prompt.port, f"/?state={st}&code={code}&scope=x")

    threading.Thread(target=run, daemon=True).start()


def _login(
    config: Config, prompt: PromptCapture, paste: Callable[[], str] = no_paste, **kw: Any
) -> str:
    return asyncio.run(oauth.login(config, prompt, paste, **kw))


def test_login_via_loopback_stores_entry(
    google: FakeGoogle, mem_keyring: MemoryKeyring, no_browser: list[str]
) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    assert _login(gconfig(), prompt) == EMAIL

    params = prompt.params
    assert params["code_challenge_method"] == "S256"
    assert params["scope"] == f"{CALENDAR_EVENTS_READONLY} {GMAIL_READONLY}"
    assert params["redirect_uri"].startswith("http://127.0.0.1:")
    assert no_browser == []  # printing only by default

    (form,) = google.forms(oauth.TOKEN_URL)
    assert form["grant_type"] == "authorization_code"
    assert form["code"] == AUTH_CODE
    assert form["redirect_uri"] == params["redirect_uri"]
    assert form["client_secret"] == G_SECRET
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == params["code_challenge"]

    data = json.loads(mem_keyring.store[(SERVICE, KEY)])
    assert data["refresh_token"] == REFRESH and data["access_token"] == ACCESS
    assert data["email"] == EMAIL and data["v"] == 1
    assert set(mem_keyring.store) == {(SERVICE, KEY)}

    shown = "\n".join(prompt.texts)
    for secret in SECRETS:
        assert secret not in shown
    assert form["code_verifier"] not in shown


def test_login_opens_browser_only_with_flag(
    google: FakeGoogle, mem_keyring: MemoryKeyring, no_browser: list[str]
) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(), prompt, open_browser=True)
    assert no_browser == [prompt.url]


def test_login_via_paste(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()

    def paste() -> str:
        assert prompt.ready.wait(10)
        return f"  {prompt.redirect_uri}?state={prompt.params['state']}&code={AUTH_CODE}\n"

    assert _login(gconfig(), prompt, paste) == EMAIL
    assert (SERVICE, KEY) in mem_keyring.store


def test_paste_empty_lines_are_ignored(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    answers = iter(["", "   "])

    def paste() -> str:
        assert prompt.ready.wait(10)
        try:
            return next(answers)
        except StopIteration:
            return f"{prompt.redirect_uri}?state={prompt.params['state']}&code={AUTH_CODE}"

    assert _login(gconfig(), prompt, paste) == EMAIL


@pytest.mark.parametrize(
    "build",
    [
        lambda p: f"http://127.0.0.1:{p.port + 1}/?state={p.params['state']}&code=c",
        lambda p: f"http://localhost:{p.port}/?state={p.params['state']}&code=c",
        lambda p: f"{p.redirect_uri}?state=forged&code=c",
        lambda p: f"{p.redirect_uri}?state={p.params['state']}&error=access_denied",
    ],
)
def test_bad_paste_fails_and_stores_nothing(
    google: FakeGoogle, mem_keyring: MemoryKeyring, build: Callable[[PromptCapture], str]
) -> None:
    prompt = PromptCapture()

    def paste() -> str:
        assert prompt.ready.wait(10)
        return build(prompt)

    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt, paste)
    assert exc.value.code == "login_failed"
    assert google.requests == []  # no token exchange
    assert mem_keyring.store == {}


def test_state_mismatch_on_loopback(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    _visit(prompt, state="forged-state")  # 404, listener keeps waiting until the timeout
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt, timeout=1.0)
    assert exc.value.code == "login_failed"
    assert google.requests == [] and mem_keyring.store == {}


def test_forged_state_then_real_redirect_wins(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    prompt = PromptCapture()

    def run() -> None:
        assert prompt.ready.wait(10)
        assert " 404" in http_get(prompt.port, "/?state=forged&code=evil")
        http_get(prompt.port, f"/?state={prompt.params['state']}&code={AUTH_CODE}")

    threading.Thread(target=run, daemon=True).start()
    assert _login(gconfig(), prompt) == EMAIL
    (form,) = google.forms(oauth.TOKEN_URL)
    assert form["code"] == AUTH_CODE


def test_expect_sets_login_hint(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(), prompt, expect=f" {EMAIL} ")
    assert prompt.params["login_hint"] == EMAIL


def test_no_login_hint_without_expect(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(), prompt)
    assert "login_hint" not in prompt.params


@pytest.mark.parametrize(
    ("granted", "needle"),
    [
        (GMAIL_READONLY, f"Missing: {CALENDAR_EVENTS_READONLY}."),  # granular box unticked
        (CALENDAR_EVENTS_READONLY, f"Missing: {GMAIL_READONLY}."),
        (
            f"{GMAIL_READONLY} {CALENDAR_EVENTS_READONLY} https://www.googleapis.com/auth/drive",
            "Not requested: https://www.googleapis.com/auth/drive.",
        ),
        (
            f"{GMAIL_READONLY} {CALENDAR_EVENTS_READONLY} <script>",
            "Not requested: 1 unrecognised scope(s).",
        ),
    ],
)
def test_granted_scope_mismatch_revokes_and_stores_nothing(
    google: FakeGoogle, mem_keyring: MemoryKeyring, granted: str, needle: str
) -> None:
    google.token_body["scope"] = granted
    prompt = PromptCapture()
    _visit(prompt)
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt)
    assert exc.value.code == "scope_mismatch"
    message = str(exc.value)
    assert needle in message and "Google" in message and "<script>" not in message
    assert google.forms(oauth.REVOKE_URL) == [{"token": REFRESH}]
    assert oauth.PROFILE_URL not in [u for _, u, _ in google.requests]
    assert mem_keyring.store == {}


@pytest.mark.parametrize(
    ("granted", "stored"),
    [
        # identity scopes Google may merge in are accepted and dropped
        (
            f"openid {GMAIL_READONLY} https://www.googleapis.com/auth/userinfo.email "
            f"{CALENDAR_EVENTS_READONLY}",
            {GMAIL_READONLY, CALENDAR_EVENTS_READONLY},
        ),
        # a previously granted hoot scope (mark_read login earlier) is kept, not revoked
        (
            f"{GMAIL_READONLY} {CALENDAR_EVENTS_READONLY} {GMAIL_MODIFY}",
            {GMAIL_READONLY, CALENDAR_EVENTS_READONLY, GMAIL_MODIFY},
        ),
    ],
)
def test_benign_extra_scopes_accepted_without_revoke(
    google: FakeGoogle, mem_keyring: MemoryKeyring, granted: str, stored: set[str]
) -> None:
    google.token_body["scope"] = granted
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(), prompt)
    assert google.forms(oauth.REVOKE_URL) == []
    assert len(mem_keyring.store) >= 1
    _, ok = oauth.classify_granted(
        [GMAIL_READONLY, CALENDAR_EVENTS_READONLY], frozenset(granted.split())
    )
    assert ok == frozenset(stored)


def test_scope_mismatch_helper() -> None:
    req = [CALENDAR_EVENTS_READONLY, GMAIL_READONLY]
    assert oauth.scope_mismatch(req, frozenset(req)) is None
    assert oauth.scope_mismatch(req, frozenset()) == (
        f"Missing: {CALENDAR_EVENTS_READONLY}, {GMAIL_READONLY}."
    )


def test_gmail_scope_invariant(monkeypatch: pytest.MonkeyPatch) -> None:
    # Mail is always enabled for Google, so a Gmail scope (needed for the profile
    # address and --expect) is always requested; a calendar-only set is refused.
    from hoot.config import CAP_CALENDAR_READ, CAP_MAIL_READ, ConfigError, enabled_capabilities

    assert CAP_MAIL_READ in enabled_capabilities(gconfig())
    assert CAP_MAIL_READ in enabled_capabilities(gconfig(allow_mail_mark=True))
    monkeypatch.setattr(oauth, "enabled_capabilities", lambda c: frozenset({CAP_CALENDAR_READ}))
    with pytest.raises(ConfigError, match="Gmail scope"):
        oauth.request_scopes(gconfig())


def test_wrong_host_does_not_count_then_real_redirect_wins(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    prompt = PromptCapture()

    def run() -> None:
        assert prompt.ready.wait(10)
        st = prompt.params["state"]
        assert " 404" in http_get(prompt.port, f"/?state={st}&code=x", host="evil.example.com")
        http_get(prompt.port, f"/?state={st}&code={AUTH_CODE}")

    threading.Thread(target=run, daemon=True).start()
    assert _login(gconfig(), prompt) == EMAIL


def test_replayed_code_fails(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    google.used_codes.add(AUTH_CODE)  # already redeemed once
    prompt = PromptCapture()
    _visit(prompt)
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt)
    assert exc.value.code == "login_failed"
    assert mem_keyring.store == {}


def test_timeout(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), PromptCapture(), timeout=0.3)
    assert exc.value.code == "login_failed"
    assert google.requests == [] and mem_keyring.store == {}


@pytest.mark.parametrize("missing", ["refresh_token", "access_token", "expires_in", "scope"])
def test_incomplete_token_response(
    google: FakeGoogle, mem_keyring: MemoryKeyring, missing: str
) -> None:
    del google.token_body[missing]
    prompt = PromptCapture()
    _visit(prompt)
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt)
    assert exc.value.code == "login_failed"
    assert mem_keyring.store == {}


def test_profile_failure_revokes_and_stores_nothing(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    google.profile_status = 403
    prompt = PromptCapture()
    _visit(prompt)
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt)
    assert exc.value.code == "login_failed"
    assert google.forms(oauth.REVOKE_URL) == [{"token": REFRESH}]
    assert mem_keyring.store == {}


def test_network_failure_is_auth_failed(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    google.fail_network = True
    prompt = PromptCapture()
    _visit(prompt)
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt)
    assert exc.value.code == "auth_failed"
    assert "Google" in str(exc.value)
    assert mem_keyring.store == {}


def test_expect_match_is_case_insensitive(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    assert _login(gconfig(), prompt, expect=" USER@Example.com ") == EMAIL


def test_expect_mismatch_revokes_and_stores_nothing(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    with pytest.raises(AuthError) as exc:
        _login(gconfig(account="gmail"), prompt, expect="other@example.com")
    assert exc.value.code == "account_mismatch"
    assert "Google" in str(exc.value) and "Microsoft" not in str(exc.value)
    assert google.forms(oauth.REVOKE_URL) == [{"token": REFRESH}]
    assert mem_keyring.store == {}


def test_insecure_keyring_fails_before_listener(google: FakeGoogle) -> None:
    prompt = PromptCapture()  # default test keyring backend is not allowlisted
    with pytest.raises(AuthError) as exc:
        _login(gconfig(), prompt)
    assert exc.value.code in ("keyring_insecure", "keyring_unavailable")
    assert prompt.texts == []


def test_login_requires_google_config(mem_keyring: MemoryKeyring) -> None:
    from hoot.config import ConfigError

    with pytest.raises(ConfigError, match="HOOT_GOOGLE_CLIENT_SECRET"):
        _login(gconfig(google_client_secret=None), PromptCapture())


def test_named_account_entry_and_index(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(account="gmail"), prompt)
    assert set(mem_keyring.store) == {(SERVICE, f"{KEY}:gmail"), (SERVICE, f"{KEY}/index")}
    assert json.loads(mem_keyring.store[(SERVICE, f"{KEY}/index")]) == ["gmail"]
    assert oauth.known_accounts(gconfig()) == ["gmail"]
    assert auth.known_accounts(gconfig()) == ["gmail"]
    assert not auth.has_legacy_entry(gconfig())


def test_mark_flag_requests_modify(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    google.token_body["scope"] = MODIFY_SCOPE
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(allow_mail_mark=True), prompt)
    assert GMAIL_MODIFY in prompt.params["scope"].split()
    assert GMAIL_READONLY not in prompt.params["scope"].split()
    assert auth.granted_scopes(gconfig(allow_mail_mark=True)) == set(MODIFY_SCOPE.split())


def test_dispatch_login_sync_entry_point(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    prompt = PromptCapture()
    _visit(prompt)
    assert auth.login(gconfig(account="gmail"), prompt) == EMAIL  # no paste: loopback only


# --- keyring isolation from Microsoft ------------------------------------------------


def test_google_and_microsoft_entries_never_alias(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    ms = {
        (SERVICE, MS_CLIENT): "ms-legacy-cache",
        (SERVICE, f"{MS_CLIENT}:gmail"): "ms-named-cache",
        (SERVICE, f"{MS_CLIENT}/index"): json.dumps(["gmail"]),
    }
    mem_keyring.store.update(ms)
    prompt = PromptCapture()
    _visit(prompt)
    _login(gconfig(account="gmail"), prompt)
    removed, _ = asyncio.run(oauth.logout(gconfig(account="gmail")))
    assert removed
    assert mem_keyring.store == ms  # Microsoft entries untouched
    ms_config = Config(client_id=MS_CLIENT, keyring_timeout=2.0)
    assert auth.known_accounts(ms_config) == ["gmail"]
    assert auth.known_accounts(gconfig()) == []
    for name in [k for _, k in ms]:
        assert not name.startswith("google:")


def test_store_key_cannot_contain_separators() -> None:
    from hoot.config import ConfigError, load_config

    for bad in ("1-a:b.apps.googleusercontent.com", "1-a/b.apps.googleusercontent.com"):
        with pytest.raises(ConfigError):
            load_config({"HOOT_GOOGLE_CLIENT_ID": bad})
    assert oauth.store_key(G_CLIENT_ID) == KEY
    assert store.entry_name(KEY, "gmail") == f"{KEY}:gmail"


# --- logout --------------------------------------------------------------------------


def test_logout_deletes_and_revokes(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()
    assert asyncio.run(oauth.logout(gconfig())) == (True, True)
    assert mem_keyring.store == {}
    assert google.forms(oauth.REVOKE_URL) == [{"token": REFRESH}]


def test_logout_revokes_before_deleting(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()
    seen: list[bool] = []
    original = google.handler

    def spy(request: httpx2.Request) -> httpx2.Response:
        seen.append((SERVICE, KEY) in mem_keyring.store)
        return original(request)

    google.handler = spy  # type: ignore[method-assign]
    assert asyncio.run(oauth.logout(gconfig())) == (True, True)
    assert seen == [True]  # the entry still existed while revoking
    assert mem_keyring.store == {}


def test_logout_revoke_failure_still_removes(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()
    google.revoke_status = 400
    assert asyncio.run(oauth.logout(gconfig())) == (True, False)
    assert mem_keyring.store == {}


def test_logout_network_failure_still_removes(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = entry()
    google.fail_network = True
    assert auth.logout_detail(gconfig()) == (True, False)
    assert mem_keyring.store == {}


def test_logout_not_signed_in(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    assert asyncio.run(oauth.logout(gconfig())) == (False, False)
    assert google.requests == []


def test_logout_corrupt_entry_removed_without_revoke(
    google: FakeGoogle, mem_keyring: MemoryKeyring
) -> None:
    mem_keyring.store[(SERVICE, KEY)] = "{not json"
    assert auth.logout(gconfig()) is True
    assert google.requests == [] and mem_keyring.store == {}


def test_logout_named_updates_index(google: FakeGoogle, mem_keyring: MemoryKeyring) -> None:
    mem_keyring.store[(SERVICE, f"{KEY}:a")] = entry()
    mem_keyring.store[(SERVICE, f"{KEY}:b")] = entry()
    mem_keyring.store[(SERVICE, f"{KEY}/index")] = json.dumps(["a", "b"])
    assert asyncio.run(oauth.logout(gconfig(account="a"))) == (True, True)
    assert json.loads(mem_keyring.store[(SERVICE, f"{KEY}/index")]) == ["b"]
    assert (SERVICE, f"{KEY}:b") in mem_keyring.store


def test_consent_url_per_provider() -> None:
    assert auth.consent_url(gconfig()) == "https://myaccount.google.com/permissions"
    assert auth.consent_url(Config(client_id=MS_CLIENT)) == auth.CONSENT_URL


def test_entry_repr_hides_tokens() -> None:
    parsed = oauth._parse_entry(entry())
    assert ACCESS not in repr(parsed) and REFRESH not in repr(parsed)


def test_mock_transport_type() -> None:
    assert isinstance(
        httpx2.MockTransport(lambda r: httpx2.Response(200)), httpx2.AsyncBaseTransport
    )
