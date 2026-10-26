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
}


class AuthError(Exception):
    """Authentication failure. ``code`` is one of :data:`MESSAGES`; never carries token data."""

    def __init__(self, code: str) -> None:
        if code not in MESSAGES:
            code = "auth_failed"
        self.code = code
        super().__init__(MESSAGES[code])
