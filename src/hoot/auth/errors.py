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
}


class AuthError(Exception):
    """Authentication failure. ``code`` is one of :data:`MESSAGES`; never carries token data.

    ``account`` (an already validated account name, never user content) is named in
    the message so a server bound to one account says which login to run.
    """

    def __init__(self, code: str, account: str | None = None) -> None:
        if code not in MESSAGES:
            code = "auth_failed"
        self.code = code
        self.account = account
        message = MESSAGES[code]
        if account is not None:
            message = message.replace("`hoot login`", f"`hoot login --account {account}`")
            message = f"[account {account}] {message}"
        super().__init__(message)
