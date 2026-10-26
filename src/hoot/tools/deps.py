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

    async def aclose(self) -> None:
        """Release the shared Graph client (owned by ``run_stdio``)."""
        await self.graph.aclose()


def require_deps(deps: object) -> ToolDeps:
    """Factories call this: anything other than ``ToolDeps`` is a wiring bug (TypeError)."""
    if not isinstance(deps, ToolDeps):
        raise TypeError("tool factories require hoot.tools.deps.ToolDeps")
    return deps


def make_deps(config: Config) -> ToolDeps:
    """Build production deps: Graph client fed by silent token acquisition (never interactive)."""

    async def token() -> str:
        return await auth.get_access_token(config)

    return ToolDeps(
        graph=GraphClient(token_provider=token, timezone=config.timezone), config=config
    )
