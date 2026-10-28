"""hoot-mcp: MCP server for personal Microsoft accounts via Microsoft Graph."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("hoot-mcp")
except PackageNotFoundError:  # running from a source tree without installed metadata
    __version__ = "0+unknown"
