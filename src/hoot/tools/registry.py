"""Capability table and gating (ADR-20261026-scope-capability-model).

``CAPABILITIES`` maps capability -> flag, required scopes, read/write kind and
tool factories. Mail (#8) and calendar (#9) add their factories here; the
opt-in ``mail.mark`` write (#40, ADR-20261029-mail-mark) adds ``mark_read``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from hoot.config import (
    ALWAYS_SCOPES,
    CAP_CALENDAR_READ,
    CAP_CALENDAR_WRITE,
    CAP_MAIL_MARK,
    CAP_MAIL_READ,
    CAPABILITY_SCOPES,
    Config,
    enabled_capabilities,
)
from hoot.tools.base import Kind, ToolFactory
from hoot.tools.calendar import calendar_tools
from hoot.tools.mail import mail_tools
from hoot.tools.mail_mark import mail_mark_tools

_log = logging.getLogger(__name__)

# OIDC scopes MSAL adds on its own; never counted as over-consent
# (ADR-20261026-scope-capability-model, Amendments).
OIDC_SCOPES = frozenset({"openid", "profile", "email", "offline_access"})
_SCOPE_PREFIXES = ("https://graph.microsoft.com/", "00000003-0000-0000-c000-000000000000/")


@dataclass(frozen=True, slots=True)
class Capability:
    name: str
    kind: Kind
    scopes: frozenset[str]
    config_attr: str | None = None
    """``Config`` attribute holding the parsed opt-in flag (write capabilities only)."""
    factories: tuple[ToolFactory, ...] = field(default=())

    @property
    def flag(self) -> str | None:
        """Env var that opts in, derived from ``config_attr`` (single source)."""
        return None if self.config_attr is None else f"HOOT_{self.config_attr.upper()}"

    def flag_on(self, config: Config) -> bool:
        return self.config_attr is not None and getattr(config, self.config_attr) is True


CAPABILITIES: Mapping[str, Capability] = MappingProxyType(
    {
        CAP_MAIL_READ: Capability(
            CAP_MAIL_READ,
            Kind.READ,
            frozenset({CAPABILITY_SCOPES[CAP_MAIL_READ]}),
            factories=(mail_tools,),
        ),
        CAP_CALENDAR_READ: Capability(
            CAP_CALENDAR_READ,
            Kind.READ,
            frozenset({CAPABILITY_SCOPES[CAP_CALENDAR_READ]}),
            factories=(calendar_tools,),
        ),
        CAP_CALENDAR_WRITE: Capability(
            CAP_CALENDAR_WRITE,
            Kind.WRITE,
            frozenset({CAPABILITY_SCOPES[CAP_CALENDAR_WRITE]}),
            config_attr="allow_calendar_write",
        ),
        CAP_MAIL_MARK: Capability(
            CAP_MAIL_MARK,
            Kind.WRITE,
            frozenset({CAPABILITY_SCOPES[CAP_MAIL_MARK]}),
            config_attr="allow_mail_mark",
            factories=(mail_mark_tools,),
        ),
    }
)


def scope_key(scope: str) -> str:
    """Normalise a Graph scope: strip, lower-case, drop resource prefixes."""
    key = scope.strip().lower()
    for prefix in _SCOPE_PREFIXES:
        key = key.removeprefix(prefix)
    return key


def select_capabilities(config: Config, granted_scopes: frozenset[str]) -> list[Capability]:
    """Capabilities whose tools must be registered, in table order.

    Read: always (``Mail.ReadWrite`` covers mail reads, so a mark-consented account
    still gets them). Write: iff enabled (``enabled_capabilities``) AND flag true AND
    required scopes granted AND granted scopes do not exceed enabled scopes. A
    flagged write whose scope is not granted logs one WARNING naming the re-consent
    command (account name only, never an address).
    """
    enabled = enabled_capabilities(config)
    granted = {scope_key(s) for s in granted_scopes} - OIDC_SCOPES
    allowed = {scope_key(s) for s in ALWAYS_SCOPES}
    for cap in CAPABILITIES.values():
        if cap.name in enabled:
            allowed |= {scope_key(s) for s in cap.scopes}
    over_scoped = not granted <= allowed

    selected: list[Capability] = []
    for cap in CAPABILITIES.values():
        if cap.kind is Kind.READ:
            selected.append(cap)
            continue
        if not (cap.name in enabled and cap.flag_on(config)):
            continue
        if not {scope_key(s) for s in cap.scopes} <= granted:
            login_cmd = f"hoot login --account {config.account}" if config.account else "hoot login"
            _log.warning(
                "%s is set but its scope is not granted; tools not registered. "
                "Re-consent with `%s` (flag set).",
                cap.flag,
                login_cmd,
            )
            continue
        if over_scoped:
            _log.warning(
                "%s is set and its scope is granted, but granted scopes exceed the enabled "
                "capabilities; write tools not registered. Revoke consent at "
                "https://account.live.com/consent/Manage and log in again.",
                cap.flag,
            )
            continue
        selected.append(cap)
    return selected
