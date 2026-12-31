"""Tests for Phase 0 text_status disclosure and invalid API key (401) rate limiting."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from law_service.application import DraftArticleInput, EnactLawCommand
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    Law,
    LawStatus,
    TextStatus,
)
from law_service.interfaces.http.app import create_app
from law_service.interfaces.http.auth import ConsumerAuthRegistry
from law_service.interfaces.http.dependencies import build_sqlite_container
from law_service.interfaces.http.middleware import (
    CorrelationAndRateLimitMiddleware,
    SlidingWindowRateLimiter,
)
from law_service.sdk import HttpNationalLawAdapter

CENTRAL = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    entity_id="central_legal_authority",
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)
CENTRAL_KEY = "test-central-key"


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 12, 0, 0, tzinfo=timezone.utc)


def _build_app(tmp_path: Path) -> TestClient:
    registry = ConsumerAuthRegistry.from_yaml(
        Path(__file__).resolve().parents[2] / "config" / "law_service_consumers.yaml",
        explicit_api_keys={CENTRAL_KEY: CENTRAL},
    )
    app = create_app(build_sqlite_container(tmp_path / "phase0.sqlite", auth_registry=registry))
    return TestClient(app)


def test_law_text_status_priority_and_empty_articles() -> None:
    empty = Law.enact_or_draft(
        law_id="LAW-1-2020",
        law_number="1/2020",
        title_ar="قانون بلا مواد",
        year=2020,
        instrument_type=InstrumentType.PARLIAMENTARY_LAW,
        issuing_authority="Parliament",
        effective_from=date(2020, 1, 1),
        initial_status=LawStatus.ACTIVE,
        actor_id="test",
        occurred_at=_utc(2020, 1, 1),
    )
    assert empty.text_status == TextStatus.MISSING_BODY

    from law_service.domain import ArticleStatus, ArticleVersion, EffectiveRange

    def _law_with(keywords: tuple[str, ...]) -> Law:
        art = ArticleVersion(
            law_id="LAW-2-2020",
            article_number="1",
            version=1,
            text_ar="نص تجريبي.",
            effective_range=EffectiveRange(date(2020, 1, 1), None),
            status=ArticleStatus.ACTIVE,
            enacted_by_law_id="LAW-2-2020",
        )
        return Law.enact_or_draft(
            law_id="LAW-2-2020",
            law_number="2/2020",
            title_ar="قانون تجريبي",
            year=2020,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="Parliament",
            effective_from=date(2020, 1, 1),
            initial_status=LawStatus.ACTIVE,
            articles=(art,),
            keywords=keywords,
            actor_id="test",
            occurred_at=_utc(2020, 1, 1),
        )

    assert _law_with(()).text_status == TextStatus.FULL_SPLIT
    assert _law_with(("unsplit",)).text_status == TextStatus.FULL_UNSPLIT
    assert _law_with(("unsplit", "text_from_scan")).text_status == TextStatus.OCR_SCAN
    assert (
        _law_with(("unsplit", "text_from_scan", "scan_text_doubtful")).text_status
        == TextStatus.OCR_DOUBTFUL
    )
    assert (
        _law_with(("unsplit", "text_from_scan", "scan_text_doubtful", "missing_body")).text_status
        == TextStatus.MISSING_BODY
    )


def test_text_status_exposed_on_rest_dashboard_and_sdk(tmp_path: Path) -> None:
    client = _build_app(tmp_path)
    cmd = client.app.state.container.command_service  # type: ignore[attr-defined]
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-55-2022",
            law_number="55/2022",
            title_ar="قانون بدون نص كامل",
            year=2022,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="Parliament",
            effective_from=date(2022, 1, 1),
            initial_status=LawStatus.ACTIVE,
            keywords=("missing_body", "unsplit"),
            articles=(DraftArticleInput(article_number="1", text_ar="قانون بدون نص كامل"),),
            occurred_at=_utc(2022, 1, 1),
        ),
        CENTRAL,
    )

    law_resp = client.get("/v1/laws/LAW-55-2022", headers={"X-API-Key": CENTRAL_KEY})
    assert law_resp.status_code == 200
    assert law_resp.json()["text_status"] == "missing_body"

    catalog_resp = client.get("/v1/laws", headers={"X-API-Key": CENTRAL_KEY})
    assert catalog_resp.status_code == 200
    items = catalog_resp.json()["items"]
    assert items[0]["text_status"] == "missing_body"

    search_resp = client.post(
        "/v1/laws/search",
        headers={"X-API-Key": CENTRAL_KEY},
        json={"query": "LAW-55-2022", "as_of": "2023-01-01"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["hits"][0]["text_status"] == "missing_body"

    sdk = HttpNationalLawAdapter(
        base_url="http://testserver",
        api_key=CENTRAL_KEY,
        client=client,  # type: ignore[arg-type]
    )
    view = sdk.get_law_as_of("LAW-55-2022", date(2023, 1, 1), CENTRAL)
    assert view is not None
    assert view.text_status == TextStatus.MISSING_BODY


def test_invalid_api_key_attempts_are_rate_limited(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LAW_SERVICE_INVALID_KEY_RATE_LIMIT_PER_MINUTE", "3")
    client = _build_app(tmp_path)

    statuses = [
        client.get("/v1/laws/LAW-1-2020", headers={"X-API-Key": f"bad-key-{i}"}).status_code
        for i in range(4)
    ]
    assert statuses == [401, 401, 401, 429]

    blocked = client.get("/v1/laws/LAW-1-2020", headers={"X-API-Key": "another-bad-key"})
    assert blocked.status_code == 429
    assert blocked.headers.get("Retry-After") == "60"

    # Valid authenticated key still works (separate rate-limit bucket)
    ok = client.get("/v1/dashboard/summary", headers={"X-API-Key": CENTRAL_KEY})
    assert ok.status_code == 200
