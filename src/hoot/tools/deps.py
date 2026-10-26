"""Production runtime dependencies handed to tool factories (CC-tool-registry)."""

from __future__ import annotations

from dataclasses import dataclass

from hoot import auth
from hoot.config import Config
from hoot.graph import GraphClient


@dataclass(frozen=True, slots=True)
class ToolDeps:
    """What tool factories receive: one shared Graph client plus the config."""

    graph: GraphClient
    config: Config


def make_deps(config: Config) -> ToolDeps:
    """Build production deps: Graph client fed by silent token acquisition (never interactive)."""

    async def token() -> str:
        return await auth.get_access_token(config)

    return ToolDeps(
        graph=GraphClient(token_provider=token, timezone=config.timezone), config=config
    )
