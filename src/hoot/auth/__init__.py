"""Authentication and token storage (CC-auth)."""

from hoot.auth.core import (
    AUTHORITY,
    CONSENT_URL,
    RESERVED_SCOPES,
    AuthStatus,
    consent_url,
    get_access_token,
    granted_scopes,
    has_legacy_entry,
    index_unreadable,
    known_accounts,
    login,
    logout,
    logout_detail,
    mail_mark_granted,
    request_scopes,
    status,
)
from hoot.auth.errors import AuthError
from hoot.auth.store import SERVICE, is_secure_backend

__all__ = [
    "AUTHORITY",
    "CONSENT_URL",
    "RESERVED_SCOPES",
    "SERVICE",
    "AuthError",
    "AuthStatus",
    "consent_url",
    "get_access_token",
    "granted_scopes",
    "has_legacy_entry",
    "index_unreadable",
    "is_secure_backend",
    "known_accounts",
    "login",
    "logout",
    "logout_detail",
    "mail_mark_granted",
    "request_scopes",
    "status",
]
