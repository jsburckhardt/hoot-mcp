"""Opt-in ``move_messages`` on Gmail (capability ``mail.move``, scope ``gmail.modify``).

Registered only with ``HOOT_ALLOW_MAIL_MOVE=true`` AND ``gmail.modify`` granted AND a
non-empty ``HOOT_MAIL_MOVE_FOLDERS`` (ADR-20261107-mail-move, Amendments #60). Gmail
has no folders: a move adds one owner-configured **user label** (resolved by name at
call time, never created; system labels never match) and removes ``INBOX`` in one
``modify`` request (:meth:`hoot.google.GoogleClient.move_message`). Message ids do not
change, so ``new_id`` equals the input id. A message not in the inbox still gets the
label. Same tool name and input/output models as the Microsoft tool; no content.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from hoot.config import CAP_MAIL_MOVE
from hoot.google import GoogleClient
from hoot.graph import ErrorCode, GraphError
from hoot.tools.base import Deps, Kind, ToolSpec, auth_required_message
from hoot.tools.deps import require_deps
from hoot.tools.gmail_mark import _check_ids
from hoot.tools.mail_move import (
    ANNOTATIONS,
    MAX_FOLDER_NAME,
    MAX_MOVE,
    MOVE_DEADLINE_S,
    MoveMessagesIn,
    MoveMessagesOut,
    MoveResult,
    _resolve_name,
)

_log = logging.getLogger(__name__)

SEND_WARNING: Final = (
    "HOOT_ALLOW_MAIL_MOVE is on for Google: move_messages is registered and this account's "
    "gmail.modify grant can also read, compose and SEND mail. hoot only ever sends the "
    "guarded add-configured-label/remove-INBOX request; revoke at "
    "https://myaccount.google.com/permissions when not needed."
)


async def _label_id(google: GoogleClient, name: str, account: str | None) -> str:
    try:
        return await google.resolve_move_label(name)
    except GraphError as exc:
        if exc.code == "auth_required":
            raise ToolError(auth_required_message(account)) from None
        if exc.code == "not_found":
            raise ToolError(
                "the configured label was not found exactly once among user labels; "
                "no message was moved"
            ) from None
        raise ToolError(f"label lookup failed ({exc.code}); no message was moved") from None


def _make_tools(
    google: GoogleClient,
    folders: tuple[str, ...],
    account: str | None = None,
    deadline: float | None = None,
) -> list[ToolSpec[Any, Any]]:
    class LabelMoveIn(MoveMessagesIn):
        """Per-config input model: publishes the allowlist as a JSON-schema enum."""

        folder: str = Field(
            min_length=1,
            max_length=MAX_FOLDER_NAME,
            description="Destination Gmail label name; must be one of the owner-configured "
            "folders (matched ignoring case).",
            json_schema_extra={"enum": list(folders)},
        )

    async def move_one(message_id: str, label_id: str) -> MoveResult:
        try:
            await google.move_message(message_id, label_id)
        except GraphError as exc:
            if exc.code == "not_found":
                return MoveResult(id=message_id, status="not_found")
            return MoveResult(id=message_id, status="error", error_code=exc.code)
        except Exception as exc:  # never echo exception text
            _log.warning("move_messages failed: %s", type(exc).__name__)
            return MoveResult(id=message_id, status="error", error_code="graph_error")
        return MoveResult(id=message_id, status="ok", new_id=message_id)  # Gmail ids are stable

    async def move_messages(inp: MoveMessagesIn) -> MoveMessagesOut:
        name = _resolve_name(inp.folder, folders)  # before any request
        try:
            _check_ids(inp.ids)
        except GraphError as exc:
            raise ToolError(exc.message) from None
        label_id = await _label_id(google, name, account)
        results: list[MoveResult] = []
        stop: ErrorCode | None = None
        try:
            async with asyncio.timeout(MOVE_DEADLINE_S if deadline is None else deadline):
                for message_id in inp.ids:
                    if stop is not None:  # no further requests once auth is gone
                        break
                    result = await move_one(message_id, label_id)
                    if result.error_code == "auth_required":
                        if not results:  # nothing moved: the usual sign-in error
                            raise ToolError(auth_required_message(account))
                        stop = "auth_required"
                    results.append(result)
        except TimeoutError:
            _log.warning("move_messages exceeded its deadline")
            stop = "timeout"
        for message_id in inp.ids[len(results) :]:
            results.append(MoveResult(id=message_id, status="error", error_code=stop))
        moved = sum(1 for r in results if r.status == "ok")
        _log.info("move_messages moved %d message(s)", moved)
        return MoveMessagesOut(results=results, moved=moved)

    allowed = ", ".join(folders)
    return [
        ToolSpec(
            "move_messages",
            f"Move up to {MAX_MOVE} messages into one of the owner-configured Gmail labels "
            f"({allowed}): adds that label and removes INBOX; no other label is possible and "
            "labels are never created. Returns per-id status (new_id equals the id: Gmail ids "
            "do not change), never message content. status=error means the outcome is unknown "
            "(the message may or may not have moved), not unmoved.",
            LabelMoveIn,
            MoveMessagesOut,
            move_messages,
            CAP_MAIL_MOVE,
            Kind.WRITE,
            annotations=ANNOTATIONS,
        )
    ]


def gmail_move_tools(deps: Deps) -> list[ToolSpec[Any, Any]]:
    """Factory for ``mail.move`` on Google; logs the gmail.modify send-capability warning."""
    tool_deps = require_deps(deps)
    config = tool_deps.config
    tools = _make_tools(tool_deps.require_google(), config.mail_move_folders, config.account)
    _log.warning(SEND_WARNING)
    return tools
