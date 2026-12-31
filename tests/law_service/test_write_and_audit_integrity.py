"""Regression tests for the four Phase 0 write-path and audit-chain integrity fixes."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from law_service.application import (
    AmendArticleCommand,
    DashboardQueryService,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
    LawQueryService,
    RepealArticleCommand,
    TransitionLawCommand,
)
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    ContentHash,
    InstrumentType,
    InvalidStateTransitionError,
    Law,
    LawAction,
    LawNotFoundError,
    LawStatus,
    NormHierarchyViolationError,
    next_law_status,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database
from law_service.interfaces.http.app import create_app
from law_service.interfaces.http.auth import ConsumerAuthRegistry
from law_service.interfaces.http.dependencies import build_sqlite_container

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


def _init_services(tmp_path: Path):
    db_path = tmp_path / "integrity.sqlite"
    init_sqlite_database(db_path).close()
    uow_factory = lambda: SqliteUnitOfWork(db_path)
    return db_path, LawCommandService(uow_factory), LawQueryService(uow_factory), DashboardQueryService(uow_factory)


def _enact(
    cmd: LawCommandService,
    law_id: str,
    *,
    instrument: InstrumentType = InstrumentType.PARLIAMENTARY_LAW,
    year: int = 2020,
    effective_from: date = date(2020, 1, 1),
    status: LawStatus = LawStatus.ACTIVE,
    article_text: str = "النص الأصلي للمادة الأولى.",
) -> None:
    cmd.enact_law(
        EnactLawCommand(
            law_id=law_id,
            law_number=law_id,
            title_ar=f"تشريع {law_id}",
            year=year,
            instrument_type=instrument,
            issuing_authority="Authority",
            effective_from=effective_from,
            initial_status=status,
            articles=(DraftArticleInput(article_number="1", text_ar=article_text),),
            occurred_at=_utc(year, 1, 1),
        ),
        CENTRAL,
    )


# ── Bug 1: Rank check cannot be skipped when acting_instrument is omitted ────


def test_next_law_status_requires_both_instruments_for_enacted_mutations() -> None:
    for action in (LawAction.AMEND, LawAction.REPLACE, LawAction.SUSPEND, LawAction.CANCEL):
        with pytest.raises(InvalidStateTransitionError, match="acting_instrument"):
            next_law_status(
                LawStatus.ACTIVE,
                action,
                target_instrument=InstrumentType.CONSTITUTION,
                acting_law_id="CAB-RES-1-2026",
                acting_instrument=None,
            )
        with pytest.raises(InvalidStateTransitionError, match="target_instrument"):
            next_law_status(
                LawStatus.ACTIVE,
                action,
                target_instrument=None,
                acting_law_id="CAB-RES-1-2026",
                acting_instrument=InstrumentType.CABINET_RESOLUTION,
            )

    with pytest.raises(InvalidStateTransitionError, match="acting_instrument"):
        next_law_status(
            LawStatus.SUSPENDED,
            LawAction.RESUME,
            target_instrument=InstrumentType.CONSTITUTION,
            acting_law_id="CAB-RES-1-2026",
            acting_instrument=None,
        )


def test_cabinet_resolution_cannot_repeal_constitution_even_without_acting_instrument(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "http.sqlite"
    registry = ConsumerAuthRegistry.from_yaml(
        Path(__file__).resolve().parents[2] / "config" / "law_service_consumers.yaml",
        explicit_api_keys={CENTRAL_KEY: CENTRAL},
    )
    app = create_app(build_sqlite_container(db_path, auth_registry=registry))
    client = TestClient(app)

    _enact(
        app.state.container.command_service,
        "CONST-2012",
        instrument=InstrumentType.CONSTITUTION,
        year=2012,
        effective_from=date(2012, 2, 27),
    )
    _enact(
        app.state.container.command_service,
        "CAB-RES-1-2026",
        instrument=InstrumentType.CABINET_RESOLUTION,
        year=2026,
        effective_from=date(2026, 1, 1),
    )

    resp = client.post(
        "/v1/admin/laws/CONST-2012/transitions",
        headers={"X-API-Key": CENTRAL_KEY},
        json={
            "action": "cancel",
            "effective_date": "2026-02-01",
            "acting_law_id": "CAB-RES-1-2026",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error_type"] == "NormHierarchyViolationError"


# ── Bug 2: Acting law must exist and match its declared instrument_type ──────


def test_acting_law_must_exist_and_match_stored_instrument_type(tmp_path: Path) -> None:
    _, cmd, _, _ = _init_services(tmp_path)
    _enact(cmd, "LAW-1-2020", year=2020, effective_from=date(2020, 1, 1))
    _enact(
        cmd,
        "CAB-RES-5-2024",
        instrument=InstrumentType.CABINET_RESOLUTION,
        year=2024,
        effective_from=date(2024, 1, 1),
    )

    with pytest.raises(LawNotFoundError, match="NONEXISTENT"):
        cmd.amend_article(
            AmendArticleCommand(
                target_law_id="LAW-1-2020",
                article_number="1",
                new_text_ar="تعديل من قانون غير موجود.",
                amending_law_id="LAW-NONEXISTENT-2026",
                amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
                effective_date=date(2026, 1, 1),
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    with pytest.raises(LawNotFoundError, match="NONEXISTENT"):
        cmd.repeal_article(
            RepealArticleCommand(
                target_law_id="LAW-1-2020",
                article_number="1",
                repealing_law_id="LAW-NONEXISTENT-2026",
                repealing_instrument=InstrumentType.PARLIAMENTARY_LAW,
                effective_date=date(2026, 1, 1),
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    with pytest.raises(LawNotFoundError, match="NONEXISTENT"):
        cmd.transition_law(
            TransitionLawCommand(
                target_law_id="LAW-1-2020",
                action=LawAction.CANCEL,
                effective_date=date(2026, 1, 1),
                acting_law_id="LAW-NONEXISTENT-2026",
                acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    # Spoofing a Cabinet Resolution as a Parliamentary Law must be rejected
    with pytest.raises(NormHierarchyViolationError, match="does not match"):
        cmd.amend_article(
            AmendArticleCommand(
                target_law_id="LAW-1-2020",
                article_number="1",
                new_text_ar="محاولة انتحال مرتبة قانونية.",
                amending_law_id="CAB-RES-5-2024",
                amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
                effective_date=date(2024, 6, 1),
                occurred_at=_utc(2024, 6, 1),
            ),
            CENTRAL,
        )


# ── Bug 3: Cancelling a scheduled law must not rewrite the past ──────────────


def test_cancelling_scheduled_law_after_effective_from_preserves_history(tmp_path: Path) -> None:
    _, cmd, qry, _ = _init_services(tmp_path)
    _enact(
        cmd,
        "LAW-10-2020",
        year=2020,
        effective_from=date(2020, 1, 1),
        status=LawStatus.SCHEDULED,
    )
    _enact(cmd, "LAW-99-2026", year=2026, effective_from=date(2026, 1, 1))

    # Cancelling after effective_from requires an acting law
    with pytest.raises(InvalidStateTransitionError, match="acting_law_id"):
        cmd.transition_law(
            TransitionLawCommand(
                target_law_id="LAW-10-2020",
                action=LawAction.CANCEL,
                effective_date=date(2026, 1, 1),
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    cmd.transition_law(
        TransitionLawCommand(
            target_law_id="LAW-10-2020",
            action=LawAction.CANCEL,
            effective_date=date(2026, 1, 1),
            acting_law_id="LAW-99-2026",
            acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
            occurred_at=_utc(2026, 1, 1),
        ),
        CENTRAL,
    )

    view_2021 = qry.get_law_as_of("LAW-10-2020", date(2021, 6, 1), CENTRAL)
    assert view_2021 is not None
    assert view_2021.status_as_of == LawStatus.ACTIVE
    assert view_2021.effective_to == date(2026, 1, 1)

    view_2026 = qry.get_law_as_of("LAW-10-2020", date(2026, 1, 1), CENTRAL)
    assert view_2026 is not None
    assert view_2026.status_as_of == LawStatus.CANCELLED


def test_withdrawing_future_scheduled_law_before_start_needs_no_acting_law() -> None:
    law = Law.enact_or_draft(
        law_id="LAW-50-2027",
        law_number="50/2027",
        title_ar="قانون مستقبلي",
        year=2027,
        instrument_type=InstrumentType.PARLIAMENTARY_LAW,
        issuing_authority="People's Assembly",
        effective_from=date(2027, 1, 1),
        initial_status=LawStatus.SCHEDULED,
        actor_id="official-gazette",
        occurred_at=_utc(2026, 6, 1),
    )
    law.cancel(
        effective_date=date(2026, 12, 1),
        actor_id="official-gazette",
        occurred_at=_utc(2026, 12, 1),
    )
    assert law.status == LawStatus.CANCELLED
    assert law.effective_range.effective_to is None
    assert law.status_as_of(date(2027, 6, 1)) == LawStatus.CANCELLED


# ── Bug 4: Audit chain covers article text ───────────────────────────────────


def test_direct_db_article_text_edit_breaks_chain_verified(tmp_path: Path) -> None:
    db_path, cmd, qry, dash = _init_services(tmp_path)
    _enact(cmd, "LAW-1-2024", year=2024, effective_from=date(2024, 1, 1), article_text="النص الأصلي.")

    assert dash.summary(CENTRAL).chain_verified is True
    hist_before = qry.get_law_history("LAW-1-2024", CENTRAL)
    assert hist_before is not None and hist_before.chain_verified is True

    # Simulate an attacker altering BOTH text_ar and content_hash directly in SQLite
    tampered_text = "نص مزوّر مباشرة في قاعدة البيانات."
    forged_hash = str(
        ContentHash.for_article(
            law_id="LAW-1-2024",
            article_number="1",
            version=1,
            text_ar=tampered_text,
        )
    )
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "UPDATE law_article_versions SET text_ar = ?, content_hash = ? WHERE law_id = ? AND article_number = '1' AND version = 1",
            (tampered_text, forged_hash, "LAW-1-2024"),
        )
        conn.commit()
    finally:
        conn.close()

    summary_after = dash.summary(CENTRAL)
    assert summary_after.chain_verified is False
    assert summary_after.chain_error is not None
    assert "LAW-1-2024" in summary_after.chain_error

    hist_after = qry.get_law_history("LAW-1-2024", CENTRAL)
    assert hist_after is not None and hist_after.chain_verified is False
