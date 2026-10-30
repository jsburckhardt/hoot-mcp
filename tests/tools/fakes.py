"""Test-only tool specs proving capability gating and the schema contract."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from types import MappingProxyType
from typing import Any

import httpx2
import pytest
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from hoot.config import (
    CAP_CALENDAR_READ,
    CAP_CALENDAR_WRITE,
    CAP_MAIL_MARK,
    CAP_MAIL_READ,
    Config,
)
from hoot.content import TRUST_NOTICE, Envelope, envelope, new_nonce
from hoot.graph import GraphClient
from hoot.tools import CAPABILITIES, Capability, Kind, ToolSpec, registry
from hoot.tools.deps import ToolDeps

ALL_CAPS = frozenset({CAP_MAIL_READ, CAP_CALENDAR_READ, CAP_CALENDAR_WRITE, CAP_MAIL_MARK})


def fake_deps(config: Config | None = None) -> ToolDeps:
    """ToolDeps whose Graph client never reaches the network (every call -> HTTP 500)."""

    async def token() -> str:
        return "test-token"

    graph = GraphClient(token, "UTC", httpx2.MockTransport(lambda r: httpx2.Response(500)))
    return ToolDeps(graph=graph, config=config or Config())


class EchoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=100)
    limit: int = 10


class EchoOut(BaseModel):
    content: Envelope


async def _echo(inp: EchoIn) -> EchoOut:
    return EchoOut(content=envelope({"subject": inp.text}, {}, new_nonce()))


class CreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str


class CreateOut(BaseModel):
    id: str


async def _create(inp: CreateIn) -> CreateOut:
    return CreateOut(id="fake-1")


FAKE_READ = ToolSpec(
    "fake_read", "Fake read tool.", EchoIn, EchoOut, _echo, CAP_MAIL_READ, Kind.READ, content=True
)
FAKE_WRITE = ToolSpec(
    "fake_create_event",
    "Fake calendar.write tool.",
    CreateIn,
    CreateOut,
    _create,
    CAP_CALENDAR_WRITE,
    Kind.WRITE,
    annotations=ToolAnnotations(read_only_hint=False),
)


def install(
    monkeypatch: pytest.MonkeyPatch,
    reads: Sequence[ToolSpec[Any, Any]] = (FAKE_READ,),
    writes: Sequence[ToolSpec[Any, Any]] = (FAKE_WRITE,),
    enabled: frozenset[str] | None = ALL_CAPS,
) -> None:
    """Monkeypatch the module-level capability table (and optionally enabled set)."""
    table: dict[str, Capability] = dict(CAPABILITIES)
    table[CAP_MAIL_READ] = replace(table[CAP_MAIL_READ], factories=(lambda _d: list(reads),))
    table[CAP_CALENDAR_READ] = replace(table[CAP_CALENDAR_READ], factories=())
    table[CAP_CALENDAR_WRITE] = replace(
        table[CAP_CALENDAR_WRITE], factories=(lambda _d: list(writes),)
    )
    monkeypatch.setattr(registry, "CAPABILITIES", MappingProxyType(table))
    if enabled is not None:
        monkeypatch.setattr(registry, "enabled_capabilities", lambda _c: enabled)


# Valid tool inputs/outputs per tool name (schema contract fixtures).
FIXTURES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "fake_read": (
        {"text": "hi"},
        {"content": {"untrusted": True, "notice": TRUST_NOTICE, "fields": {"subject": "x"}}},
    ),
    "fake_create_event": ({"subject": "x"}, {"id": "a"}),
}
