"""Keyring-backed persistence for the serialised MSAL token cache.

ADR-20261026-auth-token-storage: the cache lives ONLY in an allowlisted OS
keyring (service ``hoot-mcp``, username = client id). Every other backend is
refused. Keyring calls run one at a time on a daemon thread bounded by
``config.keyring_timeout``; while a timed-out call is still running every new
call fails fast, so a stale write can never land after a newer one.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Final

import keyring
from keyring.backend import KeyringBackend
from keyring.backends import chainer

from hoot.auth.errors import AuthError

SERVICE: Final = "hoot-mcp"

# Exact backend classes ("module.qualname") allowed to hold tokens. Subclasses,
# Windows, file/plaintext/null/fail and third-party backends are all refused,
# whatever their priority or a PYTHON_KEYRING_BACKEND override says.
ALLOWED_BACKENDS: frozenset[str] = frozenset(
    {
        "keyring.backends.SecretService.Keyring",
        "keyring.backends.libsecret.Keyring",
        "keyring.backends.macOS.Keyring",
    }
)

# Held from the start of a keyring call until it really finishes (even after a timeout).
_BUSY = threading.Lock()


def _qualified(backend: object) -> str:
    return f"{type(backend).__module__}.{type(backend).__qualname__}"


def is_secure_backend(backend: KeyringBackend) -> bool:
    """True only for an allowlisted class, or a plain chainer whose members all are."""
    if type(backend) is chainer.ChainerBackend:
        try:
            inner = list(backend.backends)
        except Exception:
            return False
        return bool(inner) and all(_qualified(b) in ALLOWED_BACKENDS for b in inner)
    return _qualified(backend) in ALLOWED_BACKENDS


def _run_with_timeout[T](fn: Callable[[], T], timeout: float) -> T:
    """Run ``fn`` on a daemon thread; busy, hang or error -> ``keyring_unavailable``."""
    if not _BUSY.acquire(blocking=False):
        raise AuthError("keyring_unavailable")
    box: dict[str, T] = {}
    errors: list[BaseException] = []

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # re-raised (sanitised) in the caller
            errors.append(exc)
        finally:
            _BUSY.release()

    thread = threading.Thread(target=target, name="hoot-keyring", daemon=True)
    try:
        thread.start()
    except BaseException:
        _BUSY.release()
        raise AuthError("keyring_unavailable") from None
    thread.join(timeout)
    if thread.is_alive():  # keeps _BUSY until it ends: later calls fail fast
        raise AuthError("keyring_unavailable")
    if errors:
        if isinstance(errors[0], AuthError):
            raise errors[0]
        raise AuthError("keyring_unavailable") from None
    return box["value"]


def _secure_keyring() -> KeyringBackend:
    backend = keyring.get_keyring()
    if not is_secure_backend(backend):
        raise AuthError("keyring_insecure")
    return backend


def ensure_secure(timeout: float) -> None:
    """Fail closed (``keyring_insecure``/``keyring_unavailable``) before any sign-in."""
    _run_with_timeout(_secure_keyring, timeout)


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
