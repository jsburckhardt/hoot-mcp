"""Auth test fixtures (see fakes.py)."""

from auth.fakes import (
    allow_memory_keyring,
    config,
    fake_msal,
    keyring_idle,
    mem_keyring,
    no_network,
)

__all__ = [
    "allow_memory_keyring",
    "config",
    "fake_msal",
    "keyring_idle",
    "mem_keyring",
    "no_network",
]
