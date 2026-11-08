"""Capability table and gating (ADR-20261026-scope-capability-model).

``CAPABILITIES`` maps capability -> flag, required scopes, read/write kind and
tool factories. Mail (#8) and calendar (#9) add their factories here; the
opt-in ``mail.mark`` write (#40, ADR-20261029-mail-mark) adds ``mark_read``;
``mail.move`` (#58, ADR-20261107-mail-move, Microsoft only) adds ``move_messages``.
Scopes and factories are keyed by provider (ADR-20261102-google-provider): a
server registers only its own provider's tools; the gating rules are identical.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType

from hoot.config import (
    CALENDAR_EVENTS_READONLY,
    CAP_CALENDAR_READ,
    CAP_CALENDAR_WRITE,
    CAP_MAIL_MARK,
    CAP_MAIL_MOVE,
    CAP_MAIL_READ,
    CAPABILITY_SCOPES,
    ENV_MAIL_MOVE_FOLDERS,
    GMAIL_MODIFY,
    GMAIL_READONLY,
    PROVIDER_GOOGLE,
    PROVIDER_MICROSOFT,
    Config,
    capability_scopes,
    enabled_capabilities,
)
from hoot.tools.base import Kind, ToolFactory
from hoot.tools.calendar import calendar_tools
from hoot.tools.gcal import gcal_tools
from hoot.tools.gmail import gmail_tools
from hoot.tools.gmail_mark import gmail_mark_tools
from hoot.tools.mail import mail_tools
from hoot.tools.mail_mark import mail_mark_tools
from hoot.tools.mail_move import mail_move_tools

_log = logging.getLogger(__name__)

# OIDC scopes MSAL adds on its own; never counted as over-consent
# (ADR-20261026-scope-capability-model, Amendments).
OIDC_SCOPES = frozenset({"openid", "profile", "email", "offline_access"})
_SCOPE_PREFIXES = ("https://graph.microsoft.com/", "00000003-0000-0000-c000-000000000000/")


_REVOKE_URLS: Mapping[str, str] = MappingProxyType(
    {
        PROVIDER_MICROSOFT: "https://account.live.com/consent/Manage",
        PROVIDER_GOOGLE: "https://myaccount.google.com/permissions",
    }
)


def _per_provider[T](microsoft: T, google: T) -> Mapping[str, T]:
    return MappingProxyType({PROVIDER_MICROSOFT: microsoft, PROVIDER_GOOGLE: google})


@dataclass(frozen=True, slots=True)
class Capability:
    name: str
    kind: Kind
    scopes: Mapping[str, frozenset[str]]
    """Required scopes per provider; a provider without an entry cannot enable it."""
    config_attr: str | None = None
    """``Config`` attribute holding the parsed opt-in flag (write capabilities only)."""
    factories: Mapping[str, Sequence[ToolFactory]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    """Tool factories per provider (``microsoft`` / ``google``)."""
    list_attr: str | None = None
    """``Config`` attribute of a required non-empty list (e.g. the move allowlist)."""
    list_env: str | None = None
    """Env var behind ``list_attr``, named in the WARNING when it is empty."""

    def scopes_for(self, provider: str) -> frozenset[str] | None:
        return self.scopes.get(provider)

    def factories_for(self, provider: str) -> Sequence[ToolFactory]:
        return self.factories.get(provider, ())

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
            _per_provider(
                frozenset({CAPABILITY_SCOPES[CAP_MAIL_READ]}), frozenset({GMAIL_READONLY})
            ),
            factories=_per_provider((mail_tools,), (gmail_tools,)),
        ),
        CAP_CALENDAR_READ: Capability(
            CAP_CALENDAR_READ,
            Kind.READ,
            _per_provider(
                frozenset({CAPABILITY_SCOPES[CAP_CALENDAR_READ]}),
                frozenset({CALENDAR_EVENTS_READONLY}),
            ),
            factories=_per_provider((calendar_tools,), (gcal_tools,)),
        ),
        CAP_CALENDAR_WRITE: Capability(
            CAP_CALENDAR_WRITE,
            Kind.WRITE,
            MappingProxyType(
                {PROVIDER_MICROSOFT: frozenset({CAPABILITY_SCOPES[CAP_CALENDAR_WRITE]})}
            ),
            config_attr="allow_calendar_write",
        ),
        CAP_MAIL_MARK: Capability(
            CAP_MAIL_MARK,
            Kind.WRITE,
            _per_provider(frozenset({CAPABILITY_SCOPES[CAP_MAIL_MARK]}), frozenset({GMAIL_MODIFY})),
            config_attr="allow_mail_mark",
            factories=_per_provider((mail_mark_tools,), (gmail_mark_tools,)),
        ),
        # ADR-20261107-mail-move: no Google scopes, so it cannot be enabled for Google.
        CAP_MAIL_MOVE: Capability(
            CAP_MAIL_MOVE,
            Kind.WRITE,
            MappingProxyType({PROVIDER_MICROSOFT: frozenset({CAPABILITY_SCOPES[CAP_MAIL_MOVE]})}),
            config_attr="allow_mail_move",
            factories=MappingProxyType({PROVIDER_MICROSOFT: (mail_move_tools,)}),
            list_attr="mail_move_folders",
            list_env=ENV_MAIL_MOVE_FOLDERS,
        ),
    }
)


def scope_key(scope: str, provider: str = PROVIDER_MICROSOFT) -> str:
    """Normalise a scope for comparison.

    Microsoft: strip, lower-case, drop Graph resource prefixes. Google: strip only
    (scope URLs are compared exactly, ADR-20261102-google-provider).
    """
    if provider == PROVIDER_GOOGLE:
        return scope.strip()
    key = scope.strip().lower()
    for prefix in _SCOPE_PREFIXES:
        key = key.removeprefix(prefix)
    return key


def select_capabilities(config: Config, granted_scopes: frozenset[str]) -> list[Capability]:
    """Capabilities whose tools must be registered, in table order.

    Read: always (``Mail.ReadWrite``/``gmail.modify`` cover mail reads, so a
    mark-consented account still gets them). Write: iff enabled
    (``enabled_capabilities``) AND flag true AND the provider defines its scopes AND
    its required list (``list_attr``, e.g. ``HOOT_MAIL_MOVE_FOLDERS``) is non-empty
    (else one WARNING) AND they are granted AND granted scopes do not exceed
    ``capability_scopes(enabled, provider)``. A flagged write whose scope is not
    granted logs one WARNING naming the re-consent command (account name only,
    never an address).
    """
    provider = config.provider
    enabled = enabled_capabilities(config)
    granted = {scope_key(s, provider) for s in granted_scopes}
    if provider != PROVIDER_GOOGLE:
        granted -= OIDC_SCOPES  # MSAL adds these on its own; Google gets none requested
    allowed = {scope_key(s, provider) for s in capability_scopes(enabled, provider)}
    over_scoped = not granted <= allowed
    login_cmd = "hoot login"
    if provider == PROVIDER_GOOGLE:
        login_cmd += f" --provider {PROVIDER_GOOGLE}"
    if config.account:
        login_cmd += f" --account {config.account}"

    selected: list[Capability] = []
    for cap in CAPABILITIES.values():
        if cap.kind is Kind.READ:
            selected.append(cap)
            continue
        scopes = cap.scopes_for(provider)
        if scopes is None or not cap.flag_on(config):
            continue
        # Flag set but its required list empty (today only mail.move, Microsoft only:
        # ``scopes is None`` above already skips Google). This is the server-start log;
        # ``hoot status`` reports the same misconfiguration separately on its own output.
        if (
            cap.list_attr is not None
            and provider == PROVIDER_MICROSOFT
            and not getattr(config, cap.list_attr)
        ):
            _log.warning("%s is set but %s is empty; tools not registered.", cap.flag, cap.list_env)
            continue
        if cap.name not in enabled:
            continue
        if not {scope_key(s, provider) for s in scopes} <= granted:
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
                "%s and log in again.",
                cap.flag,
                _REVOKE_URLS.get(provider, _REVOKE_URLS[PROVIDER_MICROSOFT]),
            )
            continue
        selected.append(cap)
    return selected
