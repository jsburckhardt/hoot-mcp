"""Keyring-backed persistence for the serialised MSAL token cache.

ADR-20261026-auth-token-storage: the cache lives ONLY in an allowlisted OS
keyring (service ``hoot-mcp``). Every other backend is refused.

Keyring usernames (ADR-20261028-multi-account):

- ``<client_id>``            legacy/default account (v0.1 entry, no ``--account``)
- ``<client_id>:<account>``  named account; ``account`` matches ``ACCOUNT_RE``
- ``<client_id>/index``      non-secret JSON list of named accounts (sorted names)

The separators ``:`` and ``/`` can occur in neither a client id (GUID) nor an
account name, so no account can alias the legacy entry, the index or another
account. Keyring calls run one at a time on a daemon thread bounded by
``config.keyring_timeout``; while a timed-out call is still running every new
call fails fast, so a stale write can never land after a newer one.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from typing import Final

import keyring
from keyring.backend import KeyringBackend
from keyring.backends import chainer

from hoot.auth.errors import AuthError
from hoot.config import ACCOUNT_RE

SERVICE: Final = "hoot-mcp"
_INDEX_SUFFIX: Final = "/index"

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


def valid_account(account: str) -> bool:
    """True if ``account`` is an allowed account name (``ACCOUNT_RE``, full match)."""
    return isinstance(account, str) and ACCOUNT_RE.fullmatch(account) is not None


def entry_name(client_id: str, account: str | None) -> str:
    """Keyring username of the token cache for ``account`` (None = legacy entry)."""
    if account is None:
        return client_id
    if not valid_account(account):  # defence in depth: config/CLI validate first
        raise ValueError("invalid account name")
    return f"{client_id}:{account}"


def index_name(client_id: str) -> str:
    return client_id + _INDEX_SUFFIX


def _parse_index(raw: str | None) -> list[str]:
    """Valid, unique, sorted names; anything malformed is dropped (never trusted)."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    return sorted({n for n in data if isinstance(n, str) and valid_account(n)})


def _write_index(backend: KeyringBackend, client_id: str, names: list[str]) -> None:
    current = _parse_index(backend.get_password(SERVICE, index_name(client_id)))
    if current == names:
        return
    if names:
        backend.set_password(SERVICE, index_name(client_id), json.dumps(names))
    elif backend.get_password(SERVICE, index_name(client_id)) is not None:
        backend.delete_password(SERVICE, index_name(client_id))


def load(client_id: str, account: str | None, timeout: float) -> str | None:
    """Return the serialised cache of ``account``, or None if no entry exists."""
    name = entry_name(client_id, account)
    return _run_with_timeout(lambda: _secure_keyring().get_password(SERVICE, name), timeout)


def save(
    client_id: str, account: str | None, data: str, timeout: float, *, update_index: bool = True
) -> None:
    """Store the cache of ``account``; a named account is added to the index.

    Token refresh write-backs pass ``update_index=False`` so a running server
    touches nothing but its own entry.
    """
    name = entry_name(client_id, account)

    def _save() -> None:
        backend = _secure_keyring()
        backend.set_password(SERVICE, name, data)
        if account is not None and update_index:
            names = _parse_index(backend.get_password(SERVICE, index_name(client_id)))
            _write_index(backend, client_id, sorted({*names, account}))

    _run_with_timeout(_save, timeout)


def delete(client_id: str, account: str | None, timeout: float) -> bool:
    """Delete the entry of ``account`` (and its index row); False if there was none."""
    name = entry_name(client_id, account)

    def _delete() -> bool:
        backend = _secure_keyring()
        existed = backend.get_password(SERVICE, name) is not None
        if existed:
            backend.delete_password(SERVICE, name)
        if account is not None:
            names = _parse_index(backend.get_password(SERVICE, index_name(client_id)))
            _write_index(backend, client_id, [n for n in names if n != account])
        return existed

    return _run_with_timeout(_delete, timeout)


def list_accounts(client_id: str, timeout: float) -> list[str]:
    """Named accounts from the non-secret index (validated, sorted)."""
    return _run_with_timeout(
        lambda: _parse_index(_secure_keyring().get_password(SERVICE, index_name(client_id))),
        timeout,
    )
