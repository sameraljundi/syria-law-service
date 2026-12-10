"""JSON-RPC 2.0 MCP Server (stdio + programmatic transport) for National Law AI tools."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Mapping, Optional, TextIO

from law_service import __version__
from law_service.domain import ConsumerPrincipal, NationalLawPort
from law_service.interfaces.mcp.tools import LawMcpToolkit, format_mcp_call_result

MCP_PROTOCOL_VERSION = "2024-11-05"


class McpLawServer:
    """Stateless JSON-RPC 2.0 MCP server exposing the 6 read-only National Law tools."""

    def __init__(
        self,
        law_port: NationalLawPort,
        *,
        default_principal: Optional[ConsumerPrincipal] = None,
        server_name: str = "national-law-service",
    ) -> None:
        self._toolkit = LawMcpToolkit(law_port, default_principal=default_principal)
        self._server_name = server_name

    @property
    def toolkit(self) -> LawMcpToolkit:
        return self._toolkit

    def handle_jsonrpc(
        self,
        request: Mapping[str, Any],
        *,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[dict[str, Any]]:
        """Process a single JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
        req_id = request.get("id")
        method = str(request.get("method") or "")
        params = request.get("params") or {}

        # Notifications carry no `id` and expect no JSON-RPC response
        if req_id is None and method.startswith("notifications/"):
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": self._server_name,
                        "version": __version__,
                    },
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": self._toolkit.list_tools()},
            }

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            try:
                result = self._toolkit.call_tool(
                    tool_name,
                    tool_args,
                    principal=principal,
                )
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": format_mcp_call_result(result, is_error=False),
                }
            except KeyError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": str(exc)},
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": format_mcp_call_result({"error": str(exc)}, is_error=True),
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method!r}"},
        }

    def serve_stdio(
        self,
        stdin: Optional[TextIO] = None,
        stdout: Optional[TextIO] = None,
    ) -> None:
        """Run line-delimited JSON-RPC 2.0 MCP loop over stdin/stdout."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue
            resp = self.handle_jsonrpc(msg)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()


def main() -> None:
    """Entrypoint for running `python -m law_service.interfaces.mcp.server` over stdio."""
    api_url = (os.getenv("LAW_SERVICE_API_URL") or "").strip()
    if api_url:
        from law_service.sdk.http_adapter import HttpNationalLawAdapter

        port: NationalLawPort = HttpNationalLawAdapter(
            api_url,
            api_key=os.getenv("LAW_SERVICE_API_KEY"),
        )
    else:
        from law_service.interfaces.http.dependencies import build_sqlite_container

        db_path = Path(os.getenv("LAW_SERVICE_SQLITE_PATH", "data/national_law_service.sqlite"))
        port = build_sqlite_container(db_path).query_service

    McpLawServer(port).serve_stdio()


if __name__ == "__main__":
    main()
