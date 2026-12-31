"""Step 6 E2E Contract Parity Suite: proves identical behavior across Live HTTP, MCP, Signed Snapshot, and Orchestrator ACL."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from law_service.distribution import (
    SnapshotBuilder,
    SnapshotNationalLawAdapter,
    generate_ed25519_keypair,
)
from law_service.domain import (
    CitationRef,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    ImpactStatus,
    LawSearchFilter,
    LawStatus,
)
from law_service.interfaces.http import (
    ConsumerAuthRegistry,
    build_sqlite_container,
    create_app,
)
from law_service.interfaces.mcp import McpLawServer
from law_service.sdk import (
    EntityAdminDecree,
    EntityDecreePort,
    HttpNationalLawAdapter,
    NormPrecedenceComposer,
)
from orchestrator.law_service_acl import NationalLawServiceACL

CENTRAL_KEY = "e2e-central-key"
GOV_KEY = "e2e-gov-economy-key"


class _MinistryEconomyEntityPort(EntityDecreePort):
    """Module B stub representing Ministry of Economy Administrative Decrees."""

    def search_entity_decrees(
        self,
        query: str,
        *,
        entity_id: str,
        as_of_date: date,
        max_clearance: ClearanceLevel,
        limit: int = 10,
    ) -> list[EntityAdminDecree]:
        return [
            EntityAdminDecree(
                decree_id="MOE-ADMIN-DEC-77-2022",
                entity_id="ministry_of_economy",
                title_ar="قرار وزاري بتنظيم الإعفاء الضريبي للمشاريع",
                title_en="Ministerial Admin Decree Implementing 5-Year Tax Exemption",
                text_ar="يطبق الإعفاء لمدة ٥ سنوات استناداً إلى المادة ١٤ من القانون ١٨ لعام ٢٠٢١.",
                authority_rank=50,
                clearance_level=ClearanceLevel.GOV_INTERNAL,
                legal_basis=(
                    CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1),
                ),
                score=0.92,
            )
        ]


def test_e2e_contract_parity_across_http_mcp_snapshot_and_orchestrator_acl(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "central_authority.sqlite"
    explicit_keys = {
        CENTRAL_KEY: ConsumerPrincipal(
            consumer_id="central-gazette",
            tier=ConsumerTier.CENTRAL_AUTHORITY,
            entity_id="central_legal_authority",
            clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
            can_view_drafts=True,
        ),
        GOV_KEY: ConsumerPrincipal(
            consumer_id="ministry-of-economy",
            tier=ConsumerTier.GOV_MINISTRY,
            entity_id="ministry_of_economy",
            clearance=ClearanceLevel.GOV_INTERNAL,
        ),
    }
    registry = ConsumerAuthRegistry.from_yaml(
        Path(__file__).resolve().parents[2] / "config" / "law_service_consumers.yaml",
        explicit_api_keys=explicit_keys,
    )
    container = build_sqlite_container(db_path, auth_registry=registry)
    app = create_app(container)
    http_client = TestClient(app)

    # 1. Central Legal Authority enacts Parliamentary Law 18/2021 (effective 2021-07-01)
    r_enact = http_client.post(
        "/v1/admin/laws",
        headers={"X-API-Key": CENTRAL_KEY},
        json={
            "law_id": "LAW-18-2021",
            "law_number": "Law 18/2021",
            "title_ar": "قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
            "title_en": "Investment Law 18/2021",
            "year": 2021,
            "instrument_type": "parliamentary_law",
            "issuing_authority": "People's Assembly",
            "effective_from": "2021-07-01",
            "initial_status": "active",
            "domains": ["investment", "tax"],
            "implementing_entities": ["ministry_of_economy", "ministry_of_finance"],
            "clearance_level": 10,
            "articles": [
                {
                    "article_number": "14",
                    "text_ar": "المادة ١٤: إعفاء ضريبي لمدة ٥ سنوات.",
                    "text_en": "Article 14: 5-year tax exemption.",
                }
            ],
        },
    )
    assert r_enact.status_code == 201

    # 2. Presidential Legislative Decree 9/2024 amends Art 14 effective 2024-03-15
    r_decree = http_client.post(
        "/v1/admin/laws",
        headers={"X-API-Key": CENTRAL_KEY},
        json={
            "law_id": "LEG-DECREE-9-2024",
            "law_number": "Legislative Decree 9/2024",
            "title_ar": "المرسوم التشريعي رقم ٩ لعام ٢٠٢٤",
            "year": 2024,
            "instrument_type": "legislative_decree",
            "issuing_authority": "President of the Republic",
            "effective_from": "2024-03-15",
            "initial_status": "active",
            "domains": ["investment", "tax"],
            "clearance_level": 10,
        },
    )
    assert r_decree.status_code == 201
    r_amend = http_client.post(
        "/v1/admin/laws/LAW-18-2021/articles/14/amend",
        headers={"X-API-Key": CENTRAL_KEY},
        json={
            "new_text_ar": "المادة ١٤ المعدلة: إعفاء ضريبي لمدة ١٠ سنوات.",
            "new_text_en": "Article 14 (amended): 10-year tax exemption.",
            "amending_law_id": "LEG-DECREE-9-2024",
            "amending_instrument": "legislative_decree",
            "effective_date": "2024-03-15",
            "amendment_note": "Extended tax exemption to 10 years",
        },
    )
    assert r_amend.status_code == 200

    # 3. Export Ed25519-signed air-gapped snapshot from the exact same DB
    priv_pem, pub_pem = generate_ed25519_keypair()
    snap_dir = tmp_path / "airgapped_snapshot"
    SnapshotBuilder(lambda: container.read_uow_factory()).build(
        output_dir=snap_dir,
        release_id="rel-e2e-2026-12",
        private_key_pem=priv_pem,
        record_release_in_source=False,
    )

    # 4. Instantiate ALL 4 consumer surfaces:
    gov_principal = explicit_keys[GOV_KEY]
    http_adapter = HttpNationalLawAdapter(
        base_url="http://testserver",
        api_key=GOV_KEY,
        client=http_client,  # type: ignore[arg-type]
    )
    snap_adapter = SnapshotNationalLawAdapter.load(snap_dir, public_key_pem=pub_pem)
    mcp_server = McpLawServer(container.query_service, default_principal=gov_principal)
    acl_http = NationalLawServiceACL(http_adapter, entity_port=_MinistryEconomyEntityPort())
    acl_snap = NationalLawServiceACL(snap_adapter, entity_port=_MinistryEconomyEntityPort())

    # 5. Parity Check A: Consolidated Law as_of 2022-06-01 (v1) vs 2025-01-01 (v2)
    for d, expected_ver, expected_status in (
        (date(2022, 6, 1), 1, LawStatus.ACTIVE),
        (date(2025, 1, 1), 2, LawStatus.MODIFIED),
    ):
        v_http = http_adapter.get_law_as_of("LAW-18-2021", as_of_date=d)
        v_snap = snap_adapter.get_law_as_of("LAW-18-2021", as_of_date=d, principal=gov_principal)
        v_acl = acl_snap.get_law_as_of("LAW-18-2021", as_of_date=d, metadata={"consumer_tier": "gov_ministry"})
        mcp_resp = mcp_server.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "get_law_as_of",
                    "arguments": {"law_id": "LAW-18-2021", "as_of": d.isoformat()},
                },
            }
        )
        assert mcp_resp is not None
        v_mcp = mcp_resp["result"]["structuredContent"]

        assert v_http is not None and v_snap is not None and v_acl is not None
        assert v_http == v_snap == v_acl
        assert v_http.status_as_of == expected_status
        assert len(v_http.articles) == 1
        assert v_http.articles[0].version == expected_ver
        assert v_mcp["status_as_of"] == expected_status.value
        assert v_mcp["articles"][0]["version"] == expected_ver
        assert v_mcp["articles"][0]["content_hash"] == str(v_http.articles[0].content_hash)

    # 6. Parity Check B: History & WORM chain verification
    h_http = http_adapter.get_law_history("LAW-18-2021")
    h_snap = snap_adapter.get_law_history("LAW-18-2021", principal=gov_principal)
    h_acl = acl_http.get_law_history("LAW-18-2021", metadata={"consumer_tier": "gov_ministry"})
    assert h_http is not None and h_snap is not None and h_acl is not None
    assert h_http == h_snap == h_acl
    assert h_http.chain_verified is True
    assert len(h_http.events) == 2

    # 7. Parity Check C: Entity-filtered change feed
    c_http = http_adapter.list_changes_since(0, entity_id="ministry_of_economy")
    c_snap = snap_adapter.list_changes_since(
        0, entity_id="ministry_of_economy", principal=gov_principal
    )
    c_acl = acl_snap.list_changes_since(
        0, entity_id="ministry_of_economy", metadata={"consumer_tier": "gov_ministry"}
    )
    assert c_http == c_snap == c_acl
    assert len(c_http.events) == 2

    # 8. Parity Check D: Cascade Impact Check & Module B Admin Decree `AMENDED_SUPERIOR` alert
    anchor = [CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1)]
    imp_http = http_adapter.check_citation_impacts(anchor, as_of_date=date(2025, 1, 1))
    imp_snap = snap_adapter.check_citation_impacts(
        anchor, as_of_date=date(2025, 1, 1), principal=gov_principal
    )
    imp_acl = acl_http.check_citation_impacts(
        anchor, as_of_date=date(2025, 1, 1), metadata={"consumer_tier": "gov_ministry"}
    )
    mcp_imp = mcp_server.handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "check_citation_impacts",
                "arguments": {
                    "citations": [{"law_id": "LAW-18-2021", "article_number": "14", "pinned_version": 1}],
                    "as_of": "2025-01-01",
                },
            },
        }
    )
    assert mcp_imp is not None
    assert imp_http == imp_snap == imp_acl
    assert imp_http[0].status == ImpactStatus.AMENDED_SUPERIOR
    assert imp_http[0].affecting_law_id == "LEG-DECREE-9-2024"
    assert mcp_imp["result"]["structuredContent"]["results"][0]["status"] == "amended_superior"

    # 9. End-to-End Orchestrator ACL composition: Module A ranks above Module B and flags MOE-ADMIN-DEC-77-2022
    composed_http = acl_http.compose_norm_context(
        "tax exemption investment",
        as_of_date=date(2025, 1, 1),
        entity_id="ministry_of_economy",
        metadata={"consumer_tier": "gov_ministry", "entity_id": "ministry_of_economy"},
    )
    composed_snap = acl_snap.compose_norm_context(
        "tax exemption investment",
        as_of_date=date(2025, 1, 1),
        entity_id="ministry_of_economy",
        metadata={"consumer_tier": "gov_ministry", "entity_id": "ministry_of_economy"},
    )
    assert composed_http == composed_snap
    assert composed_http.conflicts_detected == 1
    assert composed_http.stale_admin_norms[0].decree.decree_id == "MOE-ADMIN-DEC-77-2022"
    assert composed_http.stale_admin_norms[0].sync_status == "NEEDS_LEGAL_REVIEW"
    assert composed_http.national_norms[0].law_id == "LAW-18-2021"
    assert composed_http.national_norms[0].article_version == 2

    # Orchestrator RAG hit projection works cleanly
    rag_hits = acl_snap.search_rag_hits(
        "tax exemption",
        as_of_date=date(2025, 1, 1),
        metadata={"consumer_tier": "gov_ministry"},
    )
    assert len(rag_hits) == 1
    assert rag_hits[0]["payload"]["document_id"] == "LAW-18-2021"
    assert rag_hits[0]["payload"]["version"] == 2
