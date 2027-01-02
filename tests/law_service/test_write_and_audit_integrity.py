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


# ── Gap A: Citation warnings for amended laws and missing/doubtful text ──────


def test_citation_check_warns_on_missing_body_doubtful_scan_and_quoted_articles(
    tmp_path: Path,
) -> None:
    from law_service.domain import CitationRef, ImpactStatus

    _, cmd, qry, _ = _init_services(tmp_path)
    for law_id, keywords, art_num in (
        ("LAW-1-1950", ("unsplit", "missing_body"), "unsplit"),
        ("LAW-2-2025", ("text_from_scan", "scan_text_doubtful"), "1"),
        ("LAW-3-1976", ("quoted_articles", "quoted_article:17مكرر"), "17مكرر"),
    ):
        cmd.enact_law(
            EnactLawCommand(
                law_id=law_id,
                law_number=law_id,
                title_ar=f"تشريع {law_id}",
                year=int(law_id[-4:]),
                instrument_type=InstrumentType.PARLIAMENTARY_LAW,
                issuing_authority="People's Assembly",
                effective_from=date(int(law_id[-4:]), 1, 1),
                initial_status=LawStatus.ACTIVE,
                keywords=keywords,
                articles=(DraftArticleInput(article_number=art_num, text_ar="نص تجريبي."),),
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    missing_whole = qry.verify_citation(CitationRef(law_id="LAW-1-1950"), date(2026, 12, 24))
    assert missing_whole.status == ImpactStatus.ALIGNED
    assert missing_whole.needs_legal_review is True
    assert "Missing text" in missing_whole.detail

    missing_art = qry.verify_citation(
        CitationRef(law_id="LAW-1-1950", article_number="unsplit"), date(2026, 12, 24)
    )
    assert missing_art.needs_legal_review is True
    assert "Missing text" in missing_art.detail

    doubtful = qry.verify_citation(CitationRef(law_id="LAW-2-2025"), date(2026, 12, 24))
    assert doubtful.needs_legal_review is True
    assert "Doubtful scan text" in doubtful.detail

    quoted = qry.verify_citation(
        CitationRef(law_id="LAW-3-1976", article_number="17مكرر"), date(2026, 12, 24)
    )
    assert quoted.needs_legal_review is True
    assert "quotes text" in quoted.detail


def test_citation_check_warns_on_unconfirmed_and_confirmed_amendment_links(tmp_path: Path) -> None:
    from law_service.domain import CitationRef, ImpactStatus, LawRelation, RelationType

    db_path, cmd, qry, _ = _init_services(tmp_path)
    _enact(cmd, "LAW-1-2000", year=2000, effective_from=date(2000, 1, 1))
    _enact(cmd, "LAW-2-2010", year=2010, effective_from=date(2010, 1, 1))
    _enact(cmd, "LAW-3-2015", year=2015, effective_from=date(2015, 1, 1))
    _enact(cmd, "LAW-4-2020", year=2020, effective_from=date(2020, 1, 1))

    with SqliteUnitOfWork(db_path) as uow:
        uow.relations.add_relation(
            LawRelation(
                source_law_id="LAW-2-2010",
                target_law_id="LAW-1-2000",
                relation_type=RelationType.AMENDS,
                effective_date=date(2010, 1, 1),
                target_articles=("2",),
                note="unconfirmed ingested amendment/repeal/reference link",
            )
        )
        uow.relations.add_relation(
            LawRelation(
                source_law_id="LAW-4-2020",
                target_law_id="LAW-3-2015",
                relation_type=RelationType.AMENDS,
                effective_date=date(2020, 1, 1),
                target_articles=("1",),
                note="confirmed by the authority",
            )
        )
        uow.commit()

    # Unconfirmed AMENDS link warns even when citing article 1 (not in regex target_articles)
    unconf_art = qry.verify_citation(
        CitationRef(law_id="LAW-1-2000", article_number="1"), date(2026, 12, 24)
    )
    assert unconf_art.status == ImpactStatus.ALIGNED
    assert unconf_art.needs_legal_review is True
    assert unconf_art.affecting_law_id == "LAW-2-2010"

    # Confirmed but unconsolidated AMENDS link escalates to AMENDED_SUPERIOR
    conf_art = qry.verify_citation(
        CitationRef(law_id="LAW-3-2015", article_number="1"), date(2026, 12, 24)
    )
    assert conf_art.status == ImpactStatus.AMENDED_SUPERIOR
    assert conf_art.needs_legal_review is True
    assert conf_art.affecting_law_id == "LAW-4-2020"


# ── Gap B: Constitution repeal edge cases ────────────────────────────────────


def test_constitution_cannot_be_repealed_by_self_draft_or_without_acting_constitution(
    tmp_path: Path,
) -> None:
    _, cmd, qry, _ = _init_services(tmp_path)
    _enact(
        cmd,
        "CONST-2012",
        instrument=InstrumentType.CONSTITUTION,
        year=2012,
        effective_from=date(2012, 2, 27),
    )

    # Edge Case 1: Self-repeal is forbidden
    with pytest.raises(InvalidStateTransitionError, match="itself"):
        cmd.transition_law(
            TransitionLawCommand(
                target_law_id="CONST-2012",
                action=LawAction.CANCEL,
                effective_date=date(2026, 1, 1),
                acting_law_id="CONST-2012",
                acting_instrument=InstrumentType.CONSTITUTION,
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    # Edge Case 2a: Draft constitution cannot supersede an active constitution on enactment
    with pytest.raises(InvalidStateTransitionError, match="ACTIVE"):
        cmd.enact_law(
            EnactLawCommand(
                law_id="CONST-2026",
                law_number="CONST-2026",
                title_ar="مسودة دستور",
                year=2026,
                instrument_type=InstrumentType.CONSTITUTION,
                issuing_authority="Constitutional Committee",
                effective_from=date(2026, 6, 1),
                initial_status=LawStatus.DRAFT,
                supersedes_law_id="CONST-2012",
                articles=(DraftArticleInput(article_number="1", text_ar="المادة الأولى."),),
                occurred_at=_utc(2026, 1, 1),
            ),
            CENTRAL,
        )

    # Edge Case 2b: Draft constitution cannot be passed as acting_law_id to cancel CONST-2012
    _enact(
        cmd,
        "CONST-2026",
        instrument=InstrumentType.CONSTITUTION,
        year=2026,
        effective_from=date(2026, 6, 1),
        status=LawStatus.DRAFT,
    )
    with pytest.raises(InvalidStateTransitionError, match="not in force"):
        cmd.transition_law(
            TransitionLawCommand(
                target_law_id="CONST-2012",
                action=LawAction.CANCEL,
                effective_date=date(2026, 6, 1),
                acting_law_id="CONST-2026",
                acting_instrument=InstrumentType.CONSTITUTION,
                occurred_at=_utc(2026, 6, 1),
            ),
            CENTRAL,
        )

    # Edge Case 3: Even a SCHEDULED constitution cannot be withdrawn without an active constitution
    _enact(
        cmd,
        "CONST-2028",
        instrument=InstrumentType.CONSTITUTION,
        year=2028,
        effective_from=date(2028, 1, 1),
        status=LawStatus.SCHEDULED,
    )
    with pytest.raises(InvalidStateTransitionError, match="acting_law_id"):
        cmd.transition_law(
            TransitionLawCommand(
                target_law_id="CONST-2028",
                action=LawAction.CANCEL,
                effective_date=date(2027, 1, 1),
                occurred_at=_utc(2027, 1, 1),
            ),
            CENTRAL,
        )

    # Original constitution must still be ACTIVE
    live = qry.get_law_as_of("CONST-2012", date(2026, 12, 24), CENTRAL)
    assert live is not None and live.status_as_of == LawStatus.ACTIVE


# ── Gap C: Audit catches tampered wording in the 1,999 published laws ────────


def test_published_corpus_article_tamper_is_caught_with_and_without_forged_hash(
    tmp_path: Path,
) -> None:
    import shutil

    src_db = Path(__file__).resolve().parents[2] / "data" / "national_law_service.sqlite"
    if not src_db.is_file():
        pytest.skip("Unpacked published SQLite DB not present")

    copy_db = tmp_path / "published_copy.sqlite"
    shutil.copy2(src_db, copy_db)

    uow_factory = lambda: SqliteUnitOfWork(copy_db)
    qry = LawQueryService(uow_factory)
    # Use cache_laws=True to match production container behavior
    dash = DashboardQueryService(uow_factory, cache_laws=True)

    # Warm cache and verify clean baseline
    assert dash.summary(CENTRAL).chain_verified is True

    conn = sqlite3.connect(str(copy_db))
    try:
        law_id, art_num, ver, orig_text, orig_hash = conn.execute(
            "SELECT law_id, article_number, version, text_ar, content_hash "
            "FROM law_article_versions ORDER BY law_id, article_number, version LIMIT 1"
        ).fetchone()
    finally:
        conn.close()

    assert qry.get_law_history(law_id, CENTRAL).chain_verified is True

    # Mode 1: Edit text_ar ONLY (leaving stale content_hash) while cache is warm
    conn = sqlite3.connect(str(copy_db))
    try:
        conn.execute(
            "UPDATE law_article_versions SET text_ar = ? WHERE law_id = ? AND article_number = ? AND version = ?",
            (orig_text + " (معدّل)", law_id, art_num, ver),
        )
        conn.commit()
    finally:
        conn.close()

    summary_stale_hash = dash.summary(CENTRAL)
    assert summary_stale_hash.chain_verified is False
    assert summary_stale_hash.chain_error is not None
    assert qry.get_law_history(law_id, CENTRAL).chain_verified is False

    # Mode 2: Edit BOTH text_ar and content_hash (forging matching row hash)
    forged_text = orig_text + " (مزوّر)"
    forged_hash = str(
        ContentHash.for_article(
            law_id=law_id,
            article_number=art_num,
            version=ver,
            text_ar=forged_text,
        )
    )
    conn = sqlite3.connect(str(copy_db))
    try:
        conn.execute(
            "UPDATE law_article_versions SET text_ar = ?, content_hash = ? WHERE law_id = ? AND article_number = ? AND version = ?",
            (forged_text, forged_hash, law_id, art_num, ver),
        )
        conn.commit()
    finally:
        conn.close()

    summary_forged = dash.summary(CENTRAL)
    assert summary_forged.chain_verified is False
    assert law_id in (summary_forged.chain_error or "")
    assert qry.get_law_history(law_id, CENTRAL).chain_verified is False

    # Mode 3: Restore original row -> audit returns True again
    conn = sqlite3.connect(str(copy_db))
    try:
        conn.execute(
            "UPDATE law_article_versions SET text_ar = ?, content_hash = ? WHERE law_id = ? AND article_number = ? AND version = ?",
            (orig_text, orig_hash, law_id, art_num, ver),
        )
        conn.commit()
    finally:
        conn.close()

    assert dash.summary(CENTRAL).chain_verified is True
    assert qry.get_law_history(law_id, CENTRAL).chain_verified is True

