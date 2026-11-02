"""Auth errors with fixed, user-safe messages (ADR-20261026-errors-logging)."""

from __future__ import annotations

from typing import Final

MESSAGES: Final[dict[str, str]] = {
    "auth_required": "Not signed in or session expired: run `hoot login`.",
    "keyring_insecure": (
        "No secure OS keyring available (Secret Service or macOS Keychain required); "
        "refusing to store tokens."
    ),
    "keyring_unavailable": "OS keyring is locked or unreachable; unlock it and retry.",
    "login_failed": "Sign-in did not complete. Run `hoot login` again.",
    "auth_failed": "Could not reach Microsoft sign-in. Check the network and retry.",
    "account_mismatch": (
        "The signed-in Microsoft account is not the one given with --expect; nothing was stored."
    ),
    "scope_mismatch": (
        "Microsoft did not grant exactly the requested permissions; the grant was revoked and "
        "nothing was stored. Run `hoot login` again and allow every requested permission."
    ),
}


# Fixed extra sentences appended to a message (never user or token data).
HINTS: Final[dict[str, str]] = {
    "google_refresh": (
        "Google refresh token expired or revoked "
        "(apps in publishing status Testing expire after 7 days)."
    ),
}

_PROVIDER_NAMES: Final[dict[str, str]] = {"microsoft": "Microsoft", "google": "Google"}


class AuthError(Exception):
    """Authentication failure. ``code`` is one of :data:`MESSAGES`; never carries token data.

    ``account`` (an already validated account name, never user content) is named in
    the message so a server bound to one account says which login to run.
    """

    def __init__(
        self,
        code: str,
        account: str | None = None,
        *,
        provider: str = "microsoft",
        hint: str | None = None,
        detail: str | None = None,
    ) -> None:
        """``detail`` must be built by hoot from validated values only (e.g. scope names)."""
        if code not in MESSAGES:
            code = "auth_failed"
        if provider not in _PROVIDER_NAMES:
            provider = "microsoft"
        if hint not in HINTS:
            hint = None
        self.code = code
        self.account = account
        self.provider = provider
        self.hint = hint
        message = MESSAGES[code].replace("Microsoft", _PROVIDER_NAMES[provider])
        if provider != "microsoft":
            message = message.replace("`hoot login`", f"`hoot login --provider {provider}`")
        if hint is not None:
            message = f"{message} {HINTS[hint]}"
        if detail:
            message = f"{message} {detail}"
        if account is not None:
            message = message.replace("`hoot login", f"`hoot login --account {account}", 1)
            message = f"[account {account}] {message}"
        super().__init__(message)
