"""Production runtime dependencies handed to tool factories (CC-tool-registry).

One server = one provider (ADR-20261102-google-provider): ``ToolDeps`` carries
exactly one API client, the Graph client for ``microsoft`` or the Google client
for ``google``.
"""

from __future__ import annotations

from dataclasses import dataclass

from hoot import auth
from hoot.config import PROVIDER_GOOGLE, Config
from hoot.google import GoogleClient
from hoot.graph import GraphClient


@dataclass(frozen=True, slots=True)
class ToolDeps:
    """What tool factories receive: one shared API client plus the config."""

    graph: GraphClient | None
    config: Config
    google: GoogleClient | None = None

    def require_graph(self) -> GraphClient:
        """The Graph client; ``TypeError`` (wiring bug) when this server is not Microsoft."""
        if self.graph is None:
            raise TypeError("Microsoft tool factories require ToolDeps.graph")
        return self.graph

    def require_google(self) -> GoogleClient:
        """The Google client; ``TypeError`` (wiring bug) when this server is not Google."""
        if self.google is None:
            raise TypeError("Google tool factories require ToolDeps.google")
        return self.google

    async def aclose(self) -> None:
        """Release the shared client(s) (owned by ``run_stdio``)."""
        try:
            if self.graph is not None:
                await self.graph.aclose()
        finally:
            if self.google is not None:
                await self.google.aclose()


def require_deps(deps: object) -> ToolDeps:
    """Factories call this: anything other than ``ToolDeps`` is a wiring bug (TypeError)."""
    if not isinstance(deps, ToolDeps):
        raise TypeError("tool factories require hoot.tools.deps.ToolDeps")
    return deps


def make_deps(config: Config) -> ToolDeps:
    """Build production deps for ``config.provider``: exactly one client, fed by silent
    token acquisition (never interactive)."""

    async def token() -> str:
        return await auth.get_access_token(config)

    if config.provider == PROVIDER_GOOGLE:
        return ToolDeps(
            graph=None,
            config=config,
            google=GoogleClient(
                token_provider=token,
                calendar_ids=[ref.id for ref in config.google_calendars],
                move_label_names=config.mail_move_folders,
            ),
        )
    return ToolDeps(
        graph=GraphClient(token_provider=token, timezone=config.timezone), config=config
    )
