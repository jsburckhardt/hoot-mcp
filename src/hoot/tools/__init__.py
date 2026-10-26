"""Tool specs and capability registry (CC-tool-registry)."""

from hoot.tools.base import Deps, Kind, ToolFactory, ToolSpec
from hoot.tools.registry import CAPABILITIES, Capability, scope_key, select_capabilities

__all__ = [
    "CAPABILITIES",
    "Capability",
    "Deps",
    "Kind",
    "ToolFactory",
    "ToolSpec",
    "scope_key",
    "select_capabilities",
]
