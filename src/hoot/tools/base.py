"""Base types for tools: a typed, declarative :class:`ToolSpec`.

Tools are plain data; :func:`hoot.server.build_server` is the only place that
turns them into MCP tools (via ``MCPServer.add_tool``). No import-time decorators.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any

from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo


class Kind(StrEnum):
    READ = "read"
    WRITE = "write"


Deps = Any

AUTH_REQUIRED_MESSAGE = "Not signed in: run `hoot login`"


def auth_required_message(account: str | None) -> str:
    """Fixed sign-in hint shared by all tools; names the bound account (validated name)."""
    if account is None:
        return AUTH_REQUIRED_MESSAGE
    return f"Not signed in (account {account}): run `hoot login --account {account}`"


"""Runtime dependencies (Graph client, auth, ...) handed to tool factories."""


@dataclass(frozen=True, slots=True)
class ToolSpec[I: BaseModel, O: BaseModel]:
    """One MCP tool: typed input/output models and an async handler.

    ``kind`` must equal its capability's kind. ``content=True`` marks tools that
    return mail/calendar content: their output model MUST have a field typed
    ``hoot.content.Envelope`` (CC-sanitiser). Both are checked by ``build_server``.
    Input models MUST set ``extra="forbid"``.
    """

    name: str
    description: str
    input_model: type[I]
    output_model: type[O]
    handler: Callable[[I], Awaitable[O]]
    capability: str
    kind: Kind
    content: bool = False
    annotations: ToolAnnotations | None = None
    """MCP tool hints; required for write tools (``build_server`` checks)."""

    def as_function(self) -> Callable[..., Awaitable[O]]:
        """Return a coroutine function whose signature mirrors ``input_model``.

        MCPServer derives the input schema from the signature and the output
        schema from the return annotation, so arguments stay top-level.
        """
        model = self.input_model
        handler = self.handler

        async def call(**kwargs: Any) -> O:
            return await handler(model.model_validate(kwargs))

        params = [
            inspect.Parameter(
                field_name,
                inspect.Parameter.KEYWORD_ONLY,
                annotation=_published(field),
                default=(
                    inspect.Parameter.empty
                    if field.is_required()
                    else field.get_default(call_default_factory=True)
                ),
            )
            for field_name, field in model.model_fields.items()
        ]
        call.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
            params, return_annotation=self.output_model
        )
        call.__name__ = self.name
        call.__doc__ = self.description
        return call


def _published(field: FieldInfo) -> Any:
    """Field type plus its constraints/description, so the published schema matches the model.

    Without this only the bare type reaches MCPServer's signature-derived schema and
    e.g. ``min_length``/``max_length``/``uniqueItems`` would be silently dropped.
    """
    extra: dict[str, Any] = {}
    if field.description is not None:
        extra["description"] = field.description
    if field.json_schema_extra is not None:
        extra["json_schema_extra"] = field.json_schema_extra
    if not field.metadata and not extra:
        return field.annotation
    return Annotated[(field.annotation, *field.metadata, Field(**extra))]


ToolFactory = Callable[[Deps], Sequence[ToolSpec[Any, Any]]]
