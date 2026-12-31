"""Step 4 verification tests: Read-only MCP Tool Server schemas, JSON-RPC 2.0, and stdio loop."""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timezone
from pathlib import Path

from law_service.application import (
    AmendArticleCommand,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
)
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawStatus,
)
from law_service.interfaces.http import build_sqlite_container
from law_service.interfaces.mcp import MCP_PROTOCOL_VERSION, McpLawServer


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 10, 0, 0, tzinfo=timezone.utc)


def _setup_mcp_server(tmp_path: Path) -> McpLawServer:
    container = build_sqlite_container(tmp_path / "mcp.sqlite")
    central = ConsumerPrincipal(
        consumer_id="official-gazette",
        tier=ConsumerTier.CENTRAL_AUTHORITY,
        clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
        can_view_drafts=True,
    )
    cmd: LawCommandService = container.command_service
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-18-2021",
            law_number="Law 18/2021",
            title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
            title_en="Investment Law 18/2021",
            year=2021,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2021, 7, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("investment", "tax"),
            implementing_entities=("ministry_of_economy",),
            articles=(
                DraftArticleInput(
                    article_number="14",
                    text_ar="المادة ١٤: إعفاء ٥ سنوات.",
                    text_en="Article 14: 5-year tax exemption.",
                ),
            ),
            occurred_at=_utc(2021, 7, 1),
        ),
        central,
    )
    cmd.enact_law(
        EnactLawCommand(
            law_id="LEG-DECREE-9-2024",
            law_number="Legislative Decree 9/2024",
            title_ar="المرسوم التشريعي رقم ٩ لعام ٢٠٢٤",
            year=2024,
            instrument_type=InstrumentType.LEGISLATIVE_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2024, 3, 15),
            initial_status=LawStatus.ACTIVE,
            domains=("investment", "tax"),
            occurred_at=_utc(2024, 3, 15),
        ),
        central,
    )
    cmd.amend_article(
        AmendArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="14",
            new_text_ar="المادة ١٤ المعدلة: إعفاء ١٠ سنوات.",
            new_text_en="Article 14 amended: 10-year tax exemption.",
            amending_law_id="LEG-DECREE-9-2024",
            amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            occurred_at=_utc(2024, 3, 15),
        ),
        central,
    )
    return McpLawServer(container.query_service)


def test_mcp_lists_six_read_only_tools_with_valid_schemas(tmp_path: Path) -> None:
    server = _setup_mcp_server(tmp_path)

    init_resp = server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert init_resp["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION

    list_resp = server.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tools = list_resp["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names == [
        "search_laws",
        "get_law_as_of",
        "get_article_as_of",
        "get_law_history",
        "verify_citation",
        "check_citation_impacts",
    ]
    for t in tools:
        assert t["annotations"]["readOnlyHint"] is True
        assert t["annotations"]["destructiveHint"] is False
        assert t["inputSchema"]["type"] == "object"
        assert t["inputSchema"]["additionalProperties"] is False


def test_mcp_tool_calls_return_grounded_temporal_and_impact_results(tmp_path: Path) -> None:
    server = _setup_mcp_server(tmp_path)

    def _call(name: str, args: dict) -> dict:
        resp = server.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is False
        return resp["result"]["structuredContent"]

    # 1. search_laws
    s_res = _call("search_laws", {"query": "tax exemption", "as_of": "2025-01-01"})
    assert s_res["count"] >= 1
    assert s_res["hits"][0]["law_id"] == "LAW-18-2021"
    assert s_res["hits"][0]["article_version"] == 2

    # 2. get_law_as_of
    l_2022 = _call("get_law_as_of", {"law_id": "LAW-18-2021", "as_of": "2022-01-01"})
    assert l_2022["found"] is True
    assert l_2022["articles"][0]["version"] == 1

    # 3. get_article_as_of
    a_2025 = _call(
        "get_article_as_of",
        {"law_id": "LAW-18-2021", "article_number": "14", "as_of": "2025-01-01"},
    )
    assert a_2025["found"] is True
    assert a_2025["version"] == 2
    assert a_2025["enacted_by_law_id"] == "LEG-DECREE-9-2024"

    # 4. get_law_history
    h_res = _call("get_law_history", {"law_id": "LAW-18-2021"})
    assert h_res["found"] is True
    assert h_res["chain_verified"] is True
    assert len(h_res["events"]) == 2

    # 5. verify_citation
    v_res = _call(
        "verify_citation",
        {
            "law_id": "LAW-18-2021",
            "article_number": "14",
            "pinned_version": 1,
            "as_of": "2025-01-01",
        },
    )
    assert v_res["status"] == "amended_superior"
    assert v_res["needs_legal_review"] is True

    # 6. check_citation_impacts
    imp_res = _call(
        "check_citation_impacts",
        {
            "citations": [
                {"law_id": "LAW-18-2021", "article_number": "14", "pinned_version": 1},
                {"law_id": "LAW-18-2021", "article_number": "14", "pinned_version": 2},
            ],
            "as_of": "2025-01-01",
        },
    )
    assert imp_res["needs_review_count"] == 1
    assert imp_res["results"][0]["status"] == "amended_superior"
    assert imp_res["results"][1]["status"] == "aligned"


def test_mcp_stdio_transport_handles_requests_notifications_and_errors(tmp_path: Path) -> None:
    server = _setup_mcp_server(tmp_path)
    stdin_payload = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "unknown_tool"}}),
            "{bad-json",
        ]
    )
    in_buf = io.StringIO(stdin_payload)
    out_buf = io.StringIO()
    server.serve_stdio(stdin=in_buf, stdout=out_buf)

    lines = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 3  # notification produces no response
    assert lines[0]["id"] == 1 and lines[0]["result"] == {}
    assert lines[1]["id"] == 2 and lines[1]["error"]["code"] == -32602
    assert lines[2]["error"]["code"] == -32700
