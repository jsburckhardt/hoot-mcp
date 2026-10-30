"""Minimal async Microsoft Graph client."""

from hoot.graph.client import GRAPH_BASE_URL, GraphClient
from hoot.graph.errors import ErrorCode, GraphError
from hoot.graph.query import Query
from hoot.graph.validation import search_term, validate_id, validate_range, validate_write_id

__all__ = [
    "GRAPH_BASE_URL",
    "ErrorCode",
    "GraphClient",
    "GraphError",
    "Query",
    "search_term",
    "validate_id",
    "validate_range",
    "validate_write_id",
]
