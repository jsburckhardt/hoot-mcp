"""Keyring-backed persistence for the serialised MSAL token cache.

ADR-20261026-auth-token-storage: the cache lives ONLY in a secure OS keyring
(service ``hoot-mcp``, username = client id). Insecure backends are refused and
every keyring call is bounded by ``config.keyring_timeout``.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Final

import keyring
from keyring.backend import KeyringBackend
from keyring.backends import chainer, fail, null

from hoot.auth.errors import AuthError

SERVICE: Final = "hoot-mcp"

# Substrings (lower-cased "module.Class") identifying file/plaintext backends,
# e.g. keyrings.alt.file.PlaintextKeyring. No file fallback is ever allowed.
_INSECURE_MARKERS: Final = ("plaintext", "keyrings.alt", "file")


def is_secure_backend(backend: KeyringBackend) -> bool:
    """True only for real OS secret stores (never fail/null/plaintext/empty chainer)."""
    if isinstance(backend, chainer.ChainerBackend):
        inner = list(backend.backends)
        return bool(inner) and all(is_secure_backend(b) for b in inner)
    if isinstance(backend, fail.Keyring | null.Keyring):
        return False
    name = f"{type(backend).__module__}.{type(backend).__qualname__}".lower()
    if any(marker in name for marker in _INSECURE_MARKERS):
        return False
    try:
        return float(backend.priority) > 0
    except Exception:
        return False


def _run_with_timeout[T](fn: Callable[[], T], timeout: float) -> T:
    """Run ``fn`` in a daemon thread; a hang or error becomes ``auth_required``."""
    box: dict[str, T] = {}
    errors: list[BaseException] = []

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # re-raised (sanitised) in the caller
            errors.append(exc)

    thread = threading.Thread(target=target, name="hoot-keyring", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise AuthError("auth_required")
    if errors:
        if isinstance(errors[0], AuthError):
            raise errors[0]
        raise AuthError("auth_required") from None
    return box["value"]


def _secure_keyring() -> KeyringBackend:
    backend = keyring.get_keyring()
    if not is_secure_backend(backend):
        raise AuthError("keyring_insecure")
    return backend


def load(client_id: str, timeout: float) -> str | None:
    """Return the serialised cache, or None if no entry exists."""
    return _run_with_timeout(lambda: _secure_keyring().get_password(SERVICE, client_id), timeout)


def save(client_id: str, data: str, timeout: float) -> None:
    _run_with_timeout(lambda: _secure_keyring().set_password(SERVICE, client_id, data), timeout)


def delete(client_id: str, timeout: float) -> bool:
    """Delete the entry; False if there was none."""

    def _delete() -> bool:
        backend = _secure_keyring()
        if backend.get_password(SERVICE, client_id) is None:
            return False
        backend.delete_password(SERVICE, client_id)
        return True

    return _run_with_timeout(_delete, timeout)
