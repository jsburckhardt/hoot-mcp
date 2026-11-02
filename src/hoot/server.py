"""stdio MCP server: the single tool registration point (CC-tool-registry).

Nothing here writes to stdout; stdout belongs to the MCP protocol.
"""

from __future__ import annotations

import logging
import typing
from typing import Any, NoReturn

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase
from pydantic import BaseModel, ConfigDict

from hoot.config import Config
from hoot.content import Envelope
from hoot.logging import RedactionFilter, quiet_third_party, setup_logging
from hoot.tools import registry
from hoot.tools.base import Deps, Kind, ToolSpec
from hoot.tools.deps import ToolDeps

SERVER_NAME = "hoot"
_log = logging.getLogger("hoot.server")


def _has_envelope_field(model: type[BaseModel]) -> bool:
    for field in model.model_fields.values():
        ann = field.annotation
        if ann is Envelope or Envelope in typing.get_args(ann):
            return True
    return False


def _check_spec(spec: ToolSpec[Any, Any], cap: registry.Capability, names: set[str]) -> None:
    if spec.capability != cap.name:
        raise ValueError(f"tool {spec.name} declared in wrong capability")
    if spec.kind is not cap.kind:
        raise ValueError(f"tool {spec.name} kind {spec.kind} != capability kind {cap.kind}")
    if spec.content and not _has_envelope_field(spec.output_model):
        raise ValueError(f"content tool {spec.name} output has no Envelope field")
    if spec.input_model.model_config.get("extra") != "forbid":
        raise ValueError(f"tool {spec.name} input model must set extra='forbid'")
    if spec.kind is Kind.WRITE and (
        spec.annotations is None or spec.annotations.read_only_hint is not False
    ):
        raise ValueError(f"write tool {spec.name} must declare read_only_hint=False")
    if spec.name in names:
        raise ValueError(f"duplicate tool {spec.name}")


def _redact_root_handlers() -> None:
    # MCPServer.__init__ calls logging.basicConfig (mcp 2.3.0); make sure any
    # handler it (or anyone) added still redacts, and that HTTP libraries never log
    # request URLs (search terms, ids) even when the embedder skipped setup_logging.
    quiet_third_party()
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, RedactionFilter) for f in handler.filters):
            handler.addFilter(RedactionFilter())


def _forbid_extra_args(server: MCPServer, name: str) -> None:
    # Uses mcp private API (_tool_manager, fn_metadata) — valid ONLY for the pinned
    # mcp==2.3.0. Bumping mcp requires re-checking this; tests
    # (test_unknown_argument_is_rejected, schema contract) fail loudly if it breaks.
    # mcp 2.3.0 derives the input schema from the signature with extra="ignore";
    # re-derive it with extra="forbid" so the published schema has
    # additionalProperties: false and unknown keys are rejected, not dropped.
    tool = server._tool_manager.get_tool(name)
    if tool is None:  # pragma: no cover - just registered
        raise RuntimeError(f"tool {name} missing after registration")
    base = tool.fn_metadata.arg_model
    strict: type[ArgModelBase] = type(
        base.__name__,
        (base,),
        {"model_config": ConfigDict(**{**base.model_config, "extra": "forbid"})},
    )
    tool.fn_metadata.arg_model = strict
    tool.parameters = strict.model_json_schema(by_alias=True)


def _locked_add_tool(*_args: object, **_kwargs: object) -> NoReturn:
    raise RuntimeError("tool registration is closed after build_server")


def _locked_remove_tool(*_args: object, **_kwargs: object) -> NoReturn:
    raise RuntimeError("tool set is fixed after build_server")


def build_server(config: Config, granted_scopes: frozenset[str], deps: Deps) -> MCPServer:
    """Build the server with the fixed, capability-gated tool set; then lock it."""
    server = MCPServer(name=SERVER_NAME)
    _redact_root_handlers()
    names: set[str] = set()
    for cap in registry.select_capabilities(config, granted_scopes):
        for factory in cap.factories_for(config.provider):
            for spec in factory(deps):
                _check_spec(spec, cap, names)
                names.add(spec.name)
                server.add_tool(
                    spec.as_function(),
                    name=spec.name,
                    description=spec.description,
                    annotations=spec.annotations,
                    structured_output=True,
                )
                _forbid_extra_args(server, spec.name)
    server.add_tool = _locked_add_tool  # type: ignore[method-assign]
    server.remove_tool = _locked_remove_tool  # type: ignore[method-assign]
    _log.info("registered %d tools", len(names))
    return server


async def run_stdio(config: Config, granted_scopes: frozenset[str], deps: ToolDeps) -> None:
    """Configure stderr logging, then serve MCP over stdio until EOF.

    Owns the lifecycle of ``deps``: its API client (Graph or Google, by
    ``HOOT_PROVIDER``) is closed on exit (also on error).
    The server is bound to ``config.account`` (``HOOT_ACCOUNT``; None = the unnamed
    legacy entry) for its whole life: tokens are read only from that keyring entry,
    tools take no account argument, and there is no fallback to another account.
    """
    try:
        setup_logging(config.log_level)
        _log.info("bound to account %s", config.account or "(default)")
        await build_server(config, granted_scopes, deps).run_stdio_async()
    finally:
        await deps.aclose()


if __name__ == "__main__":  # pragma: no cover - thin test entry; production is `hoot serve`
    import anyio

    from hoot.config import load_config
    from hoot.tools.deps import make_deps

    _config = load_config()
    anyio.run(run_stdio, _config, frozenset[str](), make_deps(_config))
