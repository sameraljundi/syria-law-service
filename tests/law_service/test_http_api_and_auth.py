"""Step 4 verification tests: FastAPI REST routes, tiered RBAC/auth, ETag 304, rate limit, HTTP SDK, and NormPrecedenceComposer."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from law_service.domain import (
    CitationRef,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    ImpactStatus,
    InvalidValueObjectError,
    LawSearchFilter,
    LawStatus,
    UnauthorizedActionError,
)
from law_service.interfaces.http import (
    ConsumerAuthRegistry,
    build_sqlite_container,
    create_app,
)
from law_service.sdk import (
    EntityAdminDecree,
    EntityDecreePort,
    HttpNationalLawAdapter,
    NormPrecedenceComposer,
)

CENTRAL_KEY = "test-central-gazette-key"
GOV_KEY = "test-gov-ministry-economy-key"
SEMI_GOV_KEY = "test-semi-gov-electricity-key"
PRIVATE_KEY = "test-private-fintech-key"


def _build_test_app(tmp_path: Path):
    explicit_keys = {
        CENTRAL_KEY: ConsumerPrincipal(
            consumer_id="central-gazette",
            tier=ConsumerTier.CENTRAL_AUTHORITY,
            entity_id="central_legal_authority",
            clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
            can_view_drafts=True,
            rate_limit_per_minute=200,
        ),
        GOV_KEY: ConsumerPrincipal(
            consumer_id="ministry-of-economy",
            tier=ConsumerTier.GOV_MINISTRY,
            entity_id="ministry_of_economy",
            clearance=ClearanceLevel.GOV_INTERNAL,
            rate_limit_per_minute=200,
        ),
        SEMI_GOV_KEY: ConsumerPrincipal(
            consumer_id="public-electricity-corp",
            tier=ConsumerTier.SEMI_GOV,
            entity_id="public_electricity_corp",
            clearance=ClearanceLevel.SEMI_GOV_RESTRICTED,
            allowed_domains=frozenset({"energy", "tax", "investment"}),
            rate_limit_per_minute=200,
        ),
        PRIVATE_KEY: ConsumerPrincipal(
            consumer_id="private-legal-tech",
            tier=ConsumerTier.PRIVATE,
            clearance=ClearanceLevel.PUBLIC,
            allowed_domains=frozenset({"investment", "tax"}),
            rate_limit_per_minute=7,  # small threshold to verify HTTP 429 cleanly
        ),
    }
    consumers_yaml = Path(__file__).resolve().parents[2] / "config" / "law_service_consumers.yaml"
    registry = ConsumerAuthRegistry.from_yaml(
        consumers_yaml,
        explicit_api_keys=explicit_keys,
    )
    container = build_sqlite_container(tmp_path / "api.sqlite", auth_registry=registry)
    return create_app(container)


def _seed_laws_via_admin(client: TestClient) -> None:
    headers = {"X-API-Key": CENTRAL_KEY, "X-Correlation-ID": "seed-001"}

    # 1. Public Investment Law 18/2021
    resp1 = client.post(
        "/v1/admin/laws",
        headers=headers,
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
                    "text_ar": "المادة ١٤: إعفاء ضريبي للمشاريع لمدة ٥ سنوات.",
                    "text_en": "Article 14: 5-year tax exemption for investment projects.",
                }
            ],
        },
    )
    assert resp1.status_code == 201, resp1.text
    assert resp1.headers["x-correlation-id"] == "seed-001"

    # 2. Gov-internal defense/security decree (clearance=30, domain=defense)
    resp2 = client.post(
        "/v1/admin/laws",
        headers=headers,
        json={
            "law_id": "PRES-DEC-40-2025",
            "law_number": "Presidential Decree 40/2025",
            "title_ar": "مرسوم أمن الشبكات الحكومية",
            "title_en": "Government Network Security Decree",
            "year": 2025,
            "instrument_type": "presidential_decree",
            "issuing_authority": "President of the Republic",
            "effective_from": "2025-01-01",
            "initial_status": "active",
            "domains": ["defense"],
            "implementing_entities": ["ministry_of_economy"],
            "clearance_level": 30,
            "articles": [
                {
                    "article_number": "1",
                    "text_ar": "تلتزم الوزارات بضوابط الشبكة السيادية.",
                    "text_en": "Ministries must follow sovereign network controls.",
                }
            ],
        },
    )
    assert resp2.status_code == 201, resp2.text

    # 3. Draft law in investment domain (invisible to PRIVATE/SEMI_GOV/GOV)
    resp3 = client.post(
        "/v1/admin/laws",
        headers=headers,
        json={
            "law_id": "LAW-88-2026",
            "law_number": "Draft Law 88/2026",
            "title_ar": "مشروع قانون الاستثمار الجديد",
            "title_en": "Draft New Investment Bill",
            "year": 2026,
            "instrument_type": "parliamentary_law",
            "issuing_authority": "People's Assembly",
            "effective_from": "2027-01-01",
            "initial_status": "draft",
            "domains": ["investment"],
            "clearance_level": 10,
            "articles": [
                {
                    "article_number": "1",
                    "text_ar": "مسودة أولية.",
                }
            ],
        },
    )
    assert resp3.status_code == 201, resp3.text

    # 4. Public clearance law in 'criminal' domain (outside PRIVATE allowed_domains)
    resp4 = client.post(
        "/v1/admin/laws",
        headers=headers,
        json={
            "law_id": "LAW-148-1949",
            "law_number": "Legislative Decree 148/1949",
            "title_ar": "قانون العقوبات",
            "title_en": "Syrian Penal Code",
            "year": 1949,
            "instrument_type": "legislative_decree",
            "issuing_authority": "Legislative Authority",
            "effective_from": "1949-06-22",
            "initial_status": "active",
            "domains": ["criminal"],
            "clearance_level": 10,
            "articles": [{"article_number": "1", "text_ar": "لا جريمة بدون نص."}],
        },
    )
    assert resp4.status_code == 201, resp4.text


def test_tiered_auth_write_rejection_draft_and_clearance_isolation(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)
    client = TestClient(app)
    _seed_laws_via_admin(client)

    # OpenAPI schema compiles cleanly
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    assert "/v1/laws/search" in paths
    assert "/v1/laws/{law_id}" in paths
    assert "/v1/laws/{law_id}/history" in paths
    assert "/v1/laws/check-impacts" in paths
    assert "/v1/releases/changes" in paths
    assert "/v1/admin/laws" in paths

    # Health & readiness probes succeed
    assert client.get("/health").status_code == 200
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    # Unauthenticated -> 401 on admin write; Invalid token -> 401 anywhere
    assert client.post("/v1/admin/laws", json={}).status_code == 401
    assert client.get("/v1/laws/LAW-18-2021", headers={"X-API-Key": "bogus"}).status_code == 401

    # GOV_MINISTRY, SEMI_GOV, and PRIVATE keys ALL get 403 Forbidden on /v1/admin/*
    amend_body = {
        "new_text_ar": "محاولة تعديل غير مصرح بها",
        "amending_law_id": "LAW-99-2026",
        "amending_instrument": "parliamentary_law",
        "effective_date": "2026-01-01",
    }
    for read_only_key in (GOV_KEY, SEMI_GOV_KEY, PRIVATE_KEY):
        r_post = client.post(
            "/v1/admin/laws",
            headers={"Authorization": f"Bearer {read_only_key}"},
            json={
                "law_id": "LAW-X-2026",
                "law_number": "Law X/2026",
                "title_ar": "قانون",
                "year": 2026,
                "instrument_type": "parliamentary_law",
                "issuing_authority": "X",
                "effective_from": "2026-01-01",
            },
        )
        assert r_post.status_code == 403

        r_amend = client.post(
            "/v1/admin/laws/LAW-18-2021/articles/14/amend",
            headers={"X-API-Key": read_only_key},
            json=amend_body,
        )
        assert r_amend.status_code == 403

    # PRIVATE cannot see DRAFT LAW-88-2026, GOV_INTERNAL PRES-DEC-40-2025, or restricted-domain LAW-148-1949
    assert client.get("/v1/laws/LAW-88-2026", headers={"X-API-Key": PRIVATE_KEY}).status_code == 404
    assert client.get("/v1/laws/PRES-DEC-40-2025", headers={"X-API-Key": PRIVATE_KEY}).status_code == 404
    assert client.get("/v1/laws/LAW-148-1949", headers={"X-API-Key": PRIVATE_KEY}).status_code == 404
    # GOV_MINISTRY (unrestricted domains) CAN see both PRES-DEC-40-2025 and LAW-148-1949, but NOT DRAFT LAW-88-2026
    assert client.get("/v1/laws/PRES-DEC-40-2025", headers={"X-API-Key": GOV_KEY}).status_code == 200
    assert client.get("/v1/laws/LAW-148-1949", headers={"X-API-Key": GOV_KEY}).status_code == 200
    assert client.get("/v1/laws/LAW-88-2026", headers={"X-API-Key": GOV_KEY}).status_code == 404
    # CENTRAL_AUTHORITY CAN see DRAFT LAW-88-2026
    assert client.get("/v1/laws/LAW-88-2026", headers={"X-API-Key": CENTRAL_KEY}).status_code == 200

    # PRIVATE rate limit enforcement (configured limit=7 in test fixture)
    statuses = [
        client.get("/v1/laws/LAW-18-2021", headers={"X-API-Key": PRIVATE_KEY}).status_code
        for _ in range(4)
    ]
    assert 429 in statuses


def test_etag_304_amendment_invalidation_and_http_sdk_adapter(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)
    client = TestClient(app)
    _seed_laws_via_admin(client)

    # 1. Verify ETag + 304 Not Modified
    r1 = client.get(
        "/v1/laws/LAW-18-2021",
        params={"as_of": "2023-06-01"},
        headers={"X-API-Key": GOV_KEY},
    )
    assert r1.status_code == 200
    etag_v1 = r1.headers["etag"]

    r2 = client.get(
        "/v1/laws/LAW-18-2021",
        params={"as_of": "2023-06-01"},
        headers={"X-API-Key": GOV_KEY, "If-None-Match": etag_v1},
    )
    assert r2.status_code == 304

    # 2. Central Authority enacts LEG-DECREE-9-2024 and amends Art 14 effective 2024-03-15 -> new ETag when queried as_of=2025-01-01
    r_decree = client.post(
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
    r_amend = client.post(
        "/v1/admin/laws/LAW-18-2021/articles/14/amend",
        headers={"X-API-Key": CENTRAL_KEY},
        json={
            "new_text_ar": "المادة ١٤ المعدلة: إعفاء لمدة ١٠ سنوات.",
            "new_text_en": "Article 14 (amended): 10-year tax exemption.",
            "amending_law_id": "LEG-DECREE-9-2024",
            "amending_instrument": "legislative_decree",
            "effective_date": "2024-03-15",
            "amendment_note": "Extended exemption period",
        },
    )
    assert r_amend.status_code == 200
    assert r_amend.json()["affected_article_version"] == 2

    # Latest release endpoint returns active watermark
    rel = client.get("/v1/releases/latest", headers={"X-API-Key": GOV_KEY})
    assert rel.status_code == 200
    assert rel.json()["ledger_tip_seq"] == 6

    # 3. Test HttpNationalLawAdapter against TestClient covering EVERY NationalLawPort method
    sdk = HttpNationalLawAdapter(
        base_url="http://testserver",
        api_key=GOV_KEY,
        client=client,  # type: ignore[arg-type]
    )

    hits = sdk.search_laws(
        LawSearchFilter(
            query="tax exemption",
            as_of_date=date(2025, 1, 1),
            domains=("investment",),
        )
    )
    assert hits and hits[0].law_id == "LAW-18-2021"
    assert hits[0].article_version == 2

    # Second identical GET exercises internal ETag 304 cache inside HttpNationalLawAdapter
    view_2023 = sdk.get_law_as_of("LAW-18-2021", as_of_date=date(2023, 6, 1))
    view_2023_cached = sdk.get_law_as_of("LAW-18-2021", as_of_date=date(2023, 6, 1))
    assert view_2023 is not None and view_2023 == view_2023_cached
    assert view_2023.articles[0].version == 1

    art_2025 = sdk.get_article_as_of("LAW-18-2021", "14", as_of_date=date(2025, 1, 1))
    assert art_2025 is not None and art_2025.version == 2

    hist = sdk.get_law_history("LAW-18-2021")
    assert hist is not None and hist.chain_verified is True
    assert len(hist.events) == 2

    # Verify change feed & check_citation_impacts via HTTP SDK
    changes = sdk.list_changes_since(0, entity_id="ministry_of_economy")
    assert len(changes.events) >= 2
    assert all("ministry_of_economy" in ev.implementing_entities for ev in changes.events)

    impacts = sdk.check_citation_impacts(
        [CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1)],
        as_of_date=date(2025, 1, 1),
    )
    assert len(impacts) == 1
    assert impacts[0].status == ImpactStatus.AMENDED_SUPERIOR
    assert impacts[0].needs_legal_review is True
    assert impacts[0].affecting_law_id == "LEG-DECREE-9-2024"

    # Admin write via SDK key fails with UnauthorizedActionError if unauthorized token used
    bad_sdk = HttpNationalLawAdapter(base_url="http://testserver", api_key="bad", client=client)  # type: ignore[arg-type]
    with pytest.raises(UnauthorizedActionError):
        bad_sdk.get_law_as_of("LAW-18-2021")


def test_norm_precedence_composer_ranks_module_a_above_module_b_and_flags_stale_decrees(
    tmp_path: Path,
) -> None:
    app = _build_test_app(tmp_path)
    client = TestClient(app)
    _seed_laws_via_admin(client)

    # Central authority enacts LEG-DECREE-9-2024 and amends Law 18/2021 Art 14 in 2024
    r_decree = client.post(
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
    r_amend = client.post(
        "/v1/admin/laws/LAW-18-2021/articles/14/amend",
        headers={"X-API-Key": CENTRAL_KEY},
        json={
            "new_text_ar": "المادة ١٤ المعدلة: إعفاء ضريبي لمدة ١٠ سنوات.",
            "new_text_en": "Article 14 (amended): 10-year tax exemption.",
            "amending_law_id": "LEG-DECREE-9-2024",
            "amending_instrument": "legislative_decree",
            "effective_date": "2024-03-15",
        },
    )
    assert r_amend.status_code == 200

    # Module B cannot claim authority_rank > 50
    with pytest.raises(InvalidValueObjectError):
        EntityAdminDecree(
            decree_id="ILLEGAL-RANK",
            entity_id="ministry_of_economy",
            title_ar="غير صالح",
            text_ar="محاولة رفع رتبة القرار الوزاري",
            authority_rank=90,
        )

    class StubMinistryEntityPort(EntityDecreePort):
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
                # Stale ministerial decision still pinned to Law 18/2021 Art 14 v1!
                EntityAdminDecree(
                    decree_id="MOE-DEC-101-2022",
                    entity_id="ministry_of_economy",
                    title_ar="قرار وزاري بتطبيق الإعفاء الضريبي",
                    title_en="Ministerial Order Implementing 5-Year Exemption",
                    text_ar="يطبق الإعفاء لمدة ٥ سنوات وفق المادة ١٤.",
                    authority_rank=50,
                    clearance_level=ClearanceLevel.GOV_INTERNAL,
                    legal_basis=(
                        CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1),
                    ),
                    score=0.95,
                ),
                # Up-to-date circular pinned to v2
                EntityAdminDecree(
                    decree_id="MOE-CIRC-12-2024",
                    entity_id="ministry_of_economy",
                    title_ar="تعميم داخلي محدث",
                    title_en="Updated Circular on 10-Year Exemption",
                    text_ar="تطبيق الإعفاء المحدث لـ ١٠ سنوات.",
                    authority_rank=30,
                    clearance_level=ClearanceLevel.GOV_INTERNAL,
                    legal_basis=(
                        CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=2),
                    ),
                    score=0.70,
                ),
            ]

    sdk = HttpNationalLawAdapter(
        base_url="http://testserver",
        api_key=GOV_KEY,
        client=client,  # type: ignore[arg-type]
    )
    composer = NormPrecedenceComposer(sdk, StubMinistryEntityPort())

    gov_principal = ConsumerPrincipal(
        consumer_id="ministry-of-economy",
        tier=ConsumerTier.GOV_MINISTRY,
        entity_id="ministry_of_economy",
        clearance=ClearanceLevel.GOV_INTERNAL,
    )
    composed = composer.compose(
        "tax exemption investment",
        as_of_date=date(2025, 1, 1),
        entity_id="ministry_of_economy",
        principal=gov_principal,
    )

    assert len(composed.national_norms) >= 1
    assert composed.national_norms[0].authority_rank >= 60
    assert composed.conflicts_detected == 1

    assert [a.decree.decree_id for a in composed.aligned_admin_norms] == ["MOE-CIRC-12-2024"]
    assert composed.aligned_admin_norms[0].sync_status == "ALIGNED"

    assert [s.decree.decree_id for s in composed.stale_admin_norms] == ["MOE-DEC-101-2022"]
    assert composed.stale_admin_norms[0].sync_status == "NEEDS_LEGAL_REVIEW"
    assert composed.stale_admin_norms[0].impact_results[0].affecting_law_id == "LEG-DECREE-9-2024"
    # Module A always strictly ranks higher than Module B
    assert all(
        nat.authority_rank > adm.decree.authority_rank
        for nat in composed.national_norms
        for adm in composed.entity_admin_norms
    )
