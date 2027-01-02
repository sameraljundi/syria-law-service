"""Step 5 verification tests: Dashboard REST endpoints, RBAC isolation, demo-identities gate, static mount, and rate-limit exemption."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from law_service.domain import ClearanceLevel, ConsumerPrincipal, ConsumerTier
from law_service.interfaces.http import (
    ConsumerAuthRegistry,
    build_sqlite_container,
    create_app,
)

CENTRAL_KEY = "dash-central-key"
GOV_FINANCE_KEY = "dash-gov-finance-key"
PRIVATE_KEY = "dash-private-key"


def _load_seed_module():
    repo_root = Path(__file__).resolve().parents[2]
    seed_path = repo_root / "scripts" / "seed_demo_laws.py"
    spec = importlib.util.spec_from_file_location("seed_demo_laws", seed_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_seeded_dashboard_client(
    tmp_path: Path,
    *,
    enable_dashboard: bool | None = None,
) -> tuple[TestClient, dict[str, Any]]:
    db_path = tmp_path / "dashboard.sqlite"
    seed_mod = _load_seed_module()
    seed_info = seed_mod.seed(db_path)

    explicit_keys = {
        CENTRAL_KEY: ConsumerPrincipal(
            consumer_id="central-gazette",
            tier=ConsumerTier.CENTRAL_AUTHORITY,
            entity_id="central_legal_authority",
            clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
            can_view_drafts=True,
            rate_limit_per_minute=500,
        ),
        GOV_FINANCE_KEY: ConsumerPrincipal(
            consumer_id="ministry-of-finance",
            tier=ConsumerTier.GOV_MINISTRY,
            entity_id="ministry_of_finance",
            clearance=ClearanceLevel.GOV_INTERNAL,
            rate_limit_per_minute=500,
        ),
        PRIVATE_KEY: ConsumerPrincipal(
            consumer_id="private-legal-tech",
            tier=ConsumerTier.PRIVATE,
            clearance=ClearanceLevel.PUBLIC,
            allowed_domains=frozenset({"investment", "tax"}),
            rate_limit_per_minute=10,
        ),
    }
    consumers_yaml = (
        Path(__file__).resolve().parents[2] / "config" / "law_service_consumers.yaml"
    )
    registry = ConsumerAuthRegistry.from_yaml(
        consumers_yaml,
        explicit_api_keys=explicit_keys,
    )
    container = build_sqlite_container(db_path, auth_registry=registry)
    app = create_app(container, enable_dashboard=enable_dashboard)
    return TestClient(app), seed_info


def test_whoami_catalog_filters_drafts_clearance_and_pagination(tmp_path: Path) -> None:
    client, _ = _build_seeded_dashboard_client(tmp_path)

    # 1. /v1/whoami anonymous vs central authority
    r_anon = client.get("/v1/whoami")
    assert r_anon.status_code == 200
    anon_json = r_anon.json()
    assert anon_json["authenticated"] is False
    assert anon_json["tier"] == "private"
    assert anon_json["is_write_authority"] is False

    r_central = client.get("/v1/whoami", headers={"X-API-Key": CENTRAL_KEY})
    assert r_central.status_code == 200
    central_json = r_central.json()
    assert central_json["authenticated"] is True
    assert central_json["is_write_authority"] is True
    assert central_json["can_view_drafts"] is True

    # 2. Draft visibility: central + include_drafts=true includes LAW-88-2027; without drafts or as gov excludes it
    r_cat_central_drafts = client.get(
        "/v1/laws",
        params={"include_drafts": "true"},
        headers={"X-API-Key": CENTRAL_KEY},
    )
    assert r_cat_central_drafts.status_code == 200
    ids_central_drafts = {item["law_id"] for item in r_cat_central_drafts.json()["items"]}
    assert "LAW-88-2027" in ids_central_drafts

    r_cat_central_nodraft = client.get(
        "/v1/laws",
        params={"include_drafts": "false"},
        headers={"X-API-Key": CENTRAL_KEY},
    )
    assert "LAW-88-2027" not in {i["law_id"] for i in r_cat_central_nodraft.json()["items"]}

    r_cat_gov = client.get(
        "/v1/laws",
        params={"include_drafts": "true"},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    ids_gov = {i["law_id"] for i in r_cat_gov.json()["items"]}
    assert "LAW-88-2027" not in ids_gov
    assert "PRES-DEC-40-2025" in ids_gov

    # 3. PRIVATE & anonymous never see GOV_INTERNAL PRES-DEC-40-2025
    for hdrs in ({}, {"X-API-Key": PRIVATE_KEY}):
        r_priv = client.get("/v1/laws", headers=hdrs)
        assert r_priv.status_code == 200
        ids_priv = {i["law_id"] for i in r_priv.json()["items"]}
        assert "PRES-DEC-40-2025" not in ids_priv
        assert "LAW-88-2027" not in ids_priv

    # 4. Status, entity, query, and pagination filters
    r_replaced = client.get(
        "/v1/laws",
        params={"status": "replaced"},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    assert [i["law_id"] for i in r_replaced.json()["items"]] == ["LAW-10-2007"]

    r_sched = client.get(
        "/v1/laws",
        params={"status": "scheduled", "as_of": "2026-12-24"},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    assert [i["law_id"] for i in r_sched.json()["items"]] == ["LAW-5-2026"]

    r_mof = client.get(
        "/v1/laws",
        params={"entity_id": "ministry_of_finance"},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    mof_ids = {i["law_id"] for i in r_mof.json()["items"]}
    assert {"LAW-18-2021", "LAW-24-2010"}.issubset(mof_ids)

    r_q = client.get(
        "/v1/laws",
        params={"q": "investment"},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    q_ids = {i["law_id"] for i in r_q.json()["items"]}
    assert {"LAW-10-2007", "LAW-18-2021", "LEG-DECREE-9-2024"}.issubset(q_ids)

    # Pagination
    p1 = client.get(
        "/v1/laws",
        params={"limit": 3, "offset": 0},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    ).json()
    p2 = client.get(
        "/v1/laws",
        params={"limit": 3, "offset": 3},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    ).json()
    assert p1["total"] == p2["total"] and p1["total"] >= 10
    assert len(p1["items"]) == 3
    assert len(p2["items"]) == 3
    assert {i["law_id"] for i in p1["items"]}.isdisjoint(
        {i["law_id"] for i in p2["items"]}
    )


def test_dashboard_summary_and_entity_overview(tmp_path: Path) -> None:
    client, seed_info = _build_seeded_dashboard_client(tmp_path)

    r_sum = client.get(
        "/v1/dashboard/summary",
        params={"recent_limit": 5},
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    assert r_sum.status_code == 200
    summary = r_sum.json()
    assert summary["chain_verified"] is True
    assert summary["ledger_tip_seq"] == seed_info["ledger_tip_seq"]
    for expected_inst in (
        "constitution",
        "parliamentary_law",
        "legislative_decree",
        "presidential_decree",
        "cabinet_resolution",
        "national_regulation",
    ):
        assert expected_inst in summary["by_instrument_type"]

    recent = summary["recent_events"]
    assert len(recent) == 5
    seqs = [ev["seq"] for ev in recent]
    assert seqs == sorted(seqs, reverse=True)

    r_ent = client.get(
        "/v1/entities/ministry_of_finance/overview",
        headers={"X-API-Key": GOV_FINANCE_KEY},
    )
    assert r_ent.status_code == 200
    ent_ov = r_ent.json()
    assert ent_ov["entity_id"] == "ministry_of_finance"
    assert "law_amended" in ent_ov["event_counts"]
    assert "law_suspended" in ent_ov["event_counts"]


def test_demo_identities_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = _build_seeded_dashboard_client(tmp_path)

    monkeypatch.delenv("LAW_SERVICE_DEMO_MODE", raising=False)
    assert client.get("/v1/dashboard/demo-identities").status_code == 404

    monkeypatch.setenv("LAW_SERVICE_DEMO_MODE", "1")
    monkeypatch.setenv("LAW_SERVICE_CENTRAL_API_KEY", "test-central-demo-secret")
    monkeypatch.setenv("LAW_SERVICE_PRIVATE_API_KEY", "test-private-demo-secret")

    r_demo = client.get("/v1/dashboard/demo-identities")
    assert r_demo.status_code == 200
    identities = r_demo.json()
    by_id = {row["consumer_id"]: row for row in identities}
    assert by_id["central-gazette"]["api_key"] == "test-central-demo-secret"
    assert by_id["private-legal-tech"]["api_key"] == "test-private-demo-secret"


def test_static_dashboard_mount_redirect_disable_and_rate_limit_exemption(
    tmp_path: Path,
) -> None:
    client, _ = _build_seeded_dashboard_client(tmp_path)

    r_html = client.get("/dashboard/")
    assert r_html.status_code == 200
    assert "text/html" in r_html.headers["content-type"]
    assert 'id="view"' in r_html.text
    assert 'lang="en"' in r_html.text
    assert 'id="lang-switch-btn"' in r_html.text

    r_ar = client.get("/dashboard/ar/")
    assert r_ar.status_code == 200
    assert "text/html" in r_ar.headers["content-type"]
    assert 'lang="ar"' in r_ar.text
    assert 'dir="rtl"' in r_ar.text
    assert 'id="view"' in r_ar.text
    assert "خدمة القانون الوطني" in r_ar.text

    r_i18n = client.get("/dashboard/js/i18n.js")
    assert r_i18n.status_code == 200
    assert "initI18n" in r_i18n.text

    r_js = client.get("/dashboard/js/app.js")
    assert r_js.status_code == 200
    assert "javascript" in r_js.headers["content-type"]
    assert "initI18n" in r_js.text

    r_root = client.get("/", follow_redirects=False)
    assert r_root.status_code in (302, 307)
    assert r_root.headers["location"] == "/dashboard/"

    # Rate-limit exemption: 30 anonymous GETs to /dashboard/ must all succeed
    for _ in range(30):
        assert client.get("/dashboard/").status_code == 200

    # Dashboard can be explicitly disabled
    disabled_client, _ = _build_seeded_dashboard_client(
        tmp_path / "disabled",
        enable_dashboard=False,
    )
    assert disabled_client.get("/dashboard/").status_code == 404
