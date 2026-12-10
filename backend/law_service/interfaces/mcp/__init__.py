"""MCP (Model Context Protocol) read-only AI tool server for `national-law-service`."""
from __future__ import annotations

from law_service.interfaces.mcp.server import MCP_PROTOCOL_VERSION, McpLawServer
from law_service.interfaces.mcp.tools import LawMcpToolkit, McpToolSpec, format_mcp_call_result

__all__ = [
    "LawMcpToolkit",
    "MCP_PROTOCOL_VERSION",
    "McpLawServer",
    "McpToolSpec",
    "format_mcp_call_result",
]
