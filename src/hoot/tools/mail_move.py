"""Opt-in ``move_messages`` tool (capability ``mail.move``, scope ``Mail.ReadWrite``).

Registered only with ``HOOT_ALLOW_MAIL_MOVE=true`` AND ``Mail.ReadWrite`` granted AND a
non-empty ``HOOT_MAIL_MOVE_FOLDERS`` (ADR-20261107-mail-move). Messages can only be
moved into one of those owner-configured folders, resolved by display name among the
top-level mail folders at call time (never created). The result carries the caller's
ids and the validated new ids Graph assigns on move; never message content.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from hoot.config import CAP_MAIL_MOVE
from hoot.graph import ErrorCode, GraphClient, GraphError, Query, validate_write_id
from hoot.tools.base import Deps, Kind, ToolSpec, auth_required_message
from hoot.tools.deps import require_deps
from hoot.tools.mail_mark import check_write_ids

_log = logging.getLogger(__name__)

MAX_MOVE: Final = 50
# One overall budget for the moves of one call (folder lookup has the client deadline).
MOVE_DEADLINE_S: Final = 60.0
MAX_FOLDER_NAME: Final = 64
ANNOTATIONS: Final = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,  # reversible: move the message back by hand
    idempotent_hint=False,  # a repeat call fails: the old id no longer exists
    open_world_hint=True,
)


class MoveMessagesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(
        min_length=1,
        max_length=MAX_MOVE,
        json_schema_extra={"uniqueItems": True},
        description=f"1-{MAX_MOVE} unique message ids (from list_messages/search_messages).",
    )
    folder: str = Field(
        min_length=1,
        max_length=MAX_FOLDER_NAME,
        description="Destination folder name; must be one of the owner-configured folders.",
    )


class MoveResult(BaseModel):
    id: str = Field(description="The input id.")
    status: Literal["ok", "not_found", "error"] = Field(
        description="ok: moved; not_found: no such message; error: outcome unknown "
        "(may or may not have moved). Ids not attempted because the call's deadline ran "
        "out or sign-in was lost also report error, with error_code timeout or "
        "auth_required respectively.",
    )
    error_code: ErrorCode | None = None
    new_id: str | None = Field(
        default=None, description="The message's new id after the move (status ok only)."
    )


class MoveMessagesOut(BaseModel):
    results: list[MoveResult] = Field(description="One entry per input id, in input order.")
    moved: int = Field(description="Number of ids with status ok.")


def _resolve_name(folder: str, allowed: tuple[str, ...]) -> str:
    """The configured name equal to ``folder`` (case-insensitive), else ToolError."""
    key = folder.casefold()  # pydantic guarantees str
    for name in allowed:
        if name.casefold() == key:
            return name
    raise ToolError("folder is not one of the configured move folders")


async def _folder_id(graph: GraphClient, name: str, account: str | None) -> str:
    """Resolve a configured top-level folder name to its id; exactly one match required."""
    query = Query(top=2, select=("id", "displayName"), display_name=name)
    try:
        page = await graph.get("/me/mailFolders", query)
    except GraphError as exc:
        if exc.code == "auth_required":
            raise ToolError(auth_required_message(account)) from None
        # Fixed local text: only the closed ErrorCode, never Graph's/exception text.
        raise ToolError(f"folder lookup failed ({exc.code}); no message was moved") from None
    value = page.get("value")
    items = value if isinstance(value, list) else []
    matches = [
        item
        for item in items
        if isinstance(item, dict)
        and isinstance(item.get("displayName"), str)
        and item["displayName"].casefold() == name.casefold()
    ]
    if len(matches) != 1 or page.get("@odata.nextLink") is not None:
        raise ToolError(
            "the configured folder was not found exactly once among top-level mail folders"
        )
    try:
        return validate_write_id(matches[0].get("id"))  # type: ignore[arg-type]
    except GraphError:
        raise ToolError("the configured folder has an unexpected id") from None


def _make_tools(
    graph: GraphClient,
    folders: tuple[str, ...],
    account: str | None = None,
    deadline: float | None = None,
) -> list[ToolSpec[Any, Any]]:
    class FolderMoveIn(MoveMessagesIn):
        """Per-config input model: publishes the allowlist as a JSON-schema enum.

        Validation stays a plain ``str`` so matching remains case-insensitive
        (``_resolve_name``); the enum only tells the agent the valid names.
        """

        folder: str = Field(
            min_length=1,
            max_length=MAX_FOLDER_NAME,
            description="Destination folder name; must be one of the owner-configured "
            "folders (matched ignoring case).",
            json_schema_extra={"enum": list(folders)},
        )

    async def move_one(message_id: str, folder_id: str) -> MoveResult:
        try:
            new_id = await graph.move_message(message_id, folder_id)
        except GraphError as exc:
            if exc.code == "not_found":
                return MoveResult(id=message_id, status="not_found")
            return MoveResult(id=message_id, status="error", error_code=exc.code)
        except Exception as exc:  # never echo exception text
            _log.warning("move_messages failed: %s", type(exc).__name__)
            return MoveResult(id=message_id, status="error", error_code="graph_error")
        return MoveResult(id=message_id, status="ok", new_id=new_id)

    async def move_messages(inp: MoveMessagesIn) -> MoveMessagesOut:
        name = _resolve_name(inp.folder, folders)  # before any request
        try:
            check_write_ids(inp.ids)
        except GraphError as exc:
            raise ToolError(exc.message) from None
        folder_id = await _folder_id(graph, name, account)
        results: list[MoveResult] = []
        stop: ErrorCode | None = None
        try:
            async with asyncio.timeout(MOVE_DEADLINE_S if deadline is None else deadline):
                for message_id in inp.ids:
                    if stop is not None:  # no further requests once auth is gone
                        break
                    result = await move_one(message_id, folder_id)
                    if result.error_code == "auth_required":
                        if not results:  # nothing moved: the usual sign-in error
                            raise ToolError(auth_required_message(account))
                        stop = "auth_required"
                    results.append(result)
        except TimeoutError:
            _log.warning("move_messages exceeded its deadline")
            stop = "timeout"
        # Leftover ids: error (auth lost / deadline). An error does NOT mean unmoved.
        for message_id in inp.ids[len(results) :]:
            results.append(MoveResult(id=message_id, status="error", error_code=stop))
        moved = sum(1 for r in results if r.status == "ok")
        _log.info("move_messages moved %d message(s)", moved)
        return MoveMessagesOut(results=results, moved=moved)

    allowed = ", ".join(folders)
    return [
        ToolSpec(
            "move_messages",
            f"Move up to {MAX_MOVE} messages into one of the owner-configured folders "
            f"({allowed}); no other destination is possible and folders are never created. "
            "Returns per-id status and the new message id (ids change on move), never message "
            "content. status=error means the outcome is unknown (the message may or may not "
            "have moved), not unmoved.",
            FolderMoveIn,
            MoveMessagesOut,
            move_messages,
            CAP_MAIL_MOVE,
            Kind.WRITE,
            annotations=ANNOTATIONS,
        )
    ]


def mail_move_tools(deps: Deps) -> list[ToolSpec[Any, Any]]:
    """Factory for ``mail.move``. Raises ``TypeError`` unless given ``ToolDeps``."""
    tool_deps = require_deps(deps)
    config = tool_deps.config
    return _make_tools(tool_deps.require_graph(), config.mail_move_folders, config.account)
