"""Opt-in ``mark_read`` on Gmail (capability ``mail.mark``, scope ``gmail.modify``).

Registered only with ``HOOT_ALLOW_MAIL_MARK=true`` AND ``gmail.modify`` granted
(ADR-20261102-google-provider, ADR-20261029-mail-mark). It only adds/removes the
``UNREAD`` label through :meth:`hoot.google.GoogleClient.set_message_unread` (the
single request the Google write guard allows) and returns no message content.

``gmail.modify`` is wider than Microsoft ``Mail.ReadWrite``: the token can also
compose and **send** mail. The code cannot (transport guard), but the owner is
warned loudly on every start with the tool registered (threat model T13).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final

from mcp.server.mcpserver.exceptions import ToolError

from hoot.config import CAP_MAIL_MARK
from hoot.google import GoogleClient, validation
from hoot.graph import ErrorCode, GraphError
from hoot.tools.base import Deps, Kind, ToolSpec, auth_required_message
from hoot.tools.deps import require_deps
from hoot.tools.mail_mark import (
    ANNOTATIONS,
    MARK_DEADLINE_S,
    MAX_MARK,
    MarkReadIn,
    MarkReadOut,
    MarkResult,
)

_log = logging.getLogger(__name__)

SEND_WARNING: Final = (
    "HOOT_ALLOW_MAIL_MARK is on for Google: mark_read is registered and this account's "
    "gmail.modify grant can also read, compose and SEND mail. hoot only ever sends the "
    "guarded UNREAD-label request; revoke at https://myaccount.google.com/permissions "
    "when not needed."
)


def _check_ids(ids: list[str]) -> None:
    """Validate every id (Gmail hex) and uniqueness before any request."""
    for value in ids:
        validation.message_id(value)
    if len(set(ids)) != len(ids):
        raise GraphError("invalid_input")


def _make_tools(
    google: GoogleClient, account: str | None = None, deadline: float | None = None
) -> list[ToolSpec[Any, Any]]:
    async def mark_one(message_id: str, read: bool) -> MarkResult:
        try:
            await google.set_message_unread(message_id, not read)
        except GraphError as exc:
            if exc.code == "not_found":
                return MarkResult(id=message_id, status="not_found")
            return MarkResult(id=message_id, status="error", error_code=exc.code)
        except Exception as exc:  # never echo exception text
            _log.warning("mark_read failed: %s", type(exc).__name__)
            return MarkResult(id=message_id, status="error", error_code="graph_error")
        return MarkResult(id=message_id, status="ok")

    async def mark_read(inp: MarkReadIn) -> MarkReadOut:
        try:
            _check_ids(inp.ids)
        except GraphError as exc:
            raise ToolError(exc.message) from None
        results: list[MarkResult] = []
        stop: ErrorCode | None = None
        try:
            async with asyncio.timeout(MARK_DEADLINE_S if deadline is None else deadline):
                for message_id in inp.ids:
                    if stop is not None:  # no further requests once auth is gone
                        break
                    result = await mark_one(message_id, inp.read)
                    if result.error_code == "auth_required":
                        if not results:  # nothing changed: the usual sign-in error
                            raise ToolError(auth_required_message(account))
                        stop = "auth_required"
                    results.append(result)
        except TimeoutError:
            _log.warning("mark_read exceeded its deadline")
            stop = "timeout"
        for message_id in inp.ids[len(results) :]:
            results.append(MarkResult(id=message_id, status="error", error_code=stop))
        updated = sum(1 for r in results if r.status == "ok")
        _log.info("mark_read changed %d message(s)", updated)
        return MarkReadOut(results=results, updated=updated)

    return [
        ToolSpec(
            "mark_read",
            f"Mark up to {MAX_MARK} messages as read (or unread with read=false). Changes only "
            "the UNREAD label; returns per-id status, never message content. status=error means "
            "the outcome is unknown (the change may or may not have applied), not unchanged.",
            MarkReadIn,
            MarkReadOut,
            mark_read,
            CAP_MAIL_MARK,
            Kind.WRITE,
            annotations=ANNOTATIONS,
        )
    ]


def gmail_mark_tools(deps: Deps) -> list[ToolSpec[Any, Any]]:
    """Factory for ``mail.mark`` on Google; logs the gmail.modify send-capability warning."""
    tool_deps = require_deps(deps)
    tools = _make_tools(tool_deps.require_google(), tool_deps.config.account)
    _log.warning(SEND_WARNING)
    return tools
