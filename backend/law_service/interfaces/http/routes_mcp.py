"""Remote stateless Streamable HTTP MCP endpoint (`POST /mcp`).

Aligned to MCP 2026-07-28 stateless single-POST Streamable HTTP core with dual-era
2025-11-25 compatibility. Strictly read-only: exposes zero administrative write tools.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from law_service.domain import ConsumerPrincipal
from law_service.interfaces.http.dependencies import (
    LawServiceContainer,
    get_container,
    get_read_principal,
)
from law_service.interfaces.mcp.server import McpLawServer

mcp_router = APIRouter(tags=["Remote Stateless MCP (Read-Only)"])

_SUPPORTED_VERSIONS = ("2026-07-28", "2025-11-25")


@mcp_router.post("/mcp")
async def mcp_streamable_http(
    request: Request,
    response: Response,
    principal: ConsumerPrincipal = Depends(get_read_principal),
    container: LawServiceContainer = Depends(get_container),
) -> JSONResponse:
    """Handle one stateless JSON-RPC 2.0 MCP request over Streamable HTTP POST."""
    body: dict[str, Any] = await request.json()
    method = str(body.get("method") or "")
    params = body.get("params") or {}
    req_id = body.get("id")
    requested_version = request.headers.get("mcp-protocol-version", "2026-07-28")
    negotiated_version = (
        requested_version if requested_version in _SUPPORTED_VERSIONS else _SUPPORTED_VERSIONS[0]
    )

    headers = {
        "MCP-Protocol-Version": negotiated_version,
        "Mcp-Method": method,
    }
    if method == "tools/call" and isinstance(params, dict) and params.get("name"):
        headers["Mcp-Name"] = str(params["name"])

    if method == "server/discover":
        server = McpLawServer(container.query_service, default_principal=principal)
        tools_resp = server.handle_jsonrpc({"jsonrpc": "2.0", "id": req_id, "method": "tools/list"})
        tools_list = (tools_resp or {}).get("result", {}).get("tools", [])
        return JSONResponse(
            content={
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": negotiated_version,
                    "resultType": "complete",
                    "serverInfo": {"name": "syria-law-service", "version": "1.0.0"},
                    "capabilities": {"tools": {"readOnly": True}},
                    "tools": tools_list,
                },
            },
            headers=headers,
        )

    server = McpLawServer(container.query_service, default_principal=principal)
    result = server.handle_jsonrpc(body, principal=principal)
    if result is None:
        return JSONResponse(status_code=202, content={}, headers=headers)
    return JSONResponse(content=result, headers=headers)
