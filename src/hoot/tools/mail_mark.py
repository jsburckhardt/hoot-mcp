"""Opt-in ``mark_read`` tool (capability ``mail.mark``, scope ``Mail.ReadWrite``).

Registered only with ``HOOT_ALLOW_MAIL_MARK=true`` AND ``Mail.ReadWrite`` granted
(ADR-20261029-mail-mark). It changes only ``isRead`` through
:meth:`hoot.graph.GraphClient.set_message_read` and returns no message content:
ids in the result are the caller's own, already validated ids.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from hoot.config import CAP_MAIL_MARK
from hoot.graph import ErrorCode, GraphClient, GraphError, validate_write_id
from hoot.graph.validation import MAX_ID_LENGTH
from hoot.tools.base import Deps, Kind, ToolSpec, auth_required_message
from hoot.tools.deps import require_deps

_log = logging.getLogger(__name__)

MAX_MARK: Final = 50
# One overall budget per mark_read call; ids not finished by then report error/timeout.
MARK_DEADLINE_S: Final = 60.0
ANNOTATIONS: Final = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,  # only flips isRead; undo with read=!read
    idempotent_hint=True,
    open_world_hint=True,
)


class MarkReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(
        min_length=1,
        max_length=MAX_MARK,
        json_schema_extra={"uniqueItems": True},
        description=f"1-{MAX_MARK} unique message ids (from list_messages/search_messages).",
    )
    read: bool = Field(default=True, description="True marks read, false marks unread.")


class MarkResult(BaseModel):
    id: str
    status: Literal["ok", "not_found", "error"] = Field(
        description="ok: flag set; not_found: no such message; error: outcome unknown "
        "(may or may not have changed; ids left when the call's deadline ran out or "
        "sign-in was lost also report error)."
    )
    error_code: ErrorCode | None = None


class MarkReadOut(BaseModel):
    results: list[MarkResult] = Field(description="One entry per input id, in input order.")
    updated: int = Field(description="Number of ids with status ok.")


def check_write_ids(ids: list[str]) -> None:
    """Validate every id (strict write charset, no ``/``) and uniqueness before any request."""
    for value in ids:
        if not isinstance(value, str) or len(value) > MAX_ID_LENGTH:
            raise GraphError("invalid_input")
        validate_write_id(value)
    if len(set(ids)) != len(ids):
        raise GraphError("invalid_input")


def _make_tools(
    graph: GraphClient, account: str | None = None, deadline: float | None = None
) -> list[ToolSpec[Any, Any]]:
    async def mark_one(message_id: str, read: bool) -> MarkResult:
        try:
            await graph.set_message_read(message_id, read)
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
            check_write_ids(inp.ids)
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
        # Leftover ids: error (auth lost / deadline). An error does NOT mean unchanged.
        for message_id in inp.ids[len(results) :]:
            results.append(MarkResult(id=message_id, status="error", error_code=stop))
        updated = sum(1 for r in results if r.status == "ok")
        _log.info("mark_read changed %d message(s)", updated)
        return MarkReadOut(results=results, updated=updated)

    return [
        ToolSpec(
            "mark_read",
            f"Mark up to {MAX_MARK} messages as read (or unread with read=false). Changes only "
            "the read flag; returns per-id status, never message content. status=error means the "
            "outcome is unknown (the change may or may not have applied), not unchanged.",
            MarkReadIn,
            MarkReadOut,
            mark_read,
            CAP_MAIL_MARK,
            Kind.WRITE,
            annotations=ANNOTATIONS,
        )
    ]


def mail_mark_tools(deps: Deps) -> list[ToolSpec[Any, Any]]:
    """Factory for ``mail.mark``. Raises ``TypeError`` unless given ``ToolDeps``."""
    tool_deps = require_deps(deps)
    return _make_tools(tool_deps.require_graph(), tool_deps.config.account)
