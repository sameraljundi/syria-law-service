"""Step 3 verification tests: CQRS-lite Command/Query Services, Cascade Impact Engine, and Change Feed."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from law_service.application import (
    AmendArticleCommand,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
    LawQueryService,
    RepealArticleCommand,
    TransitionLawCommand,
)
from law_service.domain import (
    CitationRef,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    ImpactStatus,
    InstrumentType,
    LawAction,
    LawStatus,
    RelationType,
    UnauthorizedActionError,
)
from law_service.infrastructure.persistence import (
    SqliteUnitOfWork,
    init_sqlite_database,
)


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 10, 0, 0, tzinfo=timezone.utc)


CENTRAL_ADMIN = ConsumerPrincipal(
    consumer_id="official-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)

MINISTRY_ECONOMY = ConsumerPrincipal(
    consumer_id="ministry-of-economy-ai",
    tier=ConsumerTier.GOV_MINISTRY,
    entity_id="ministry_of_economy",
    clearance=ClearanceLevel.GOV_INTERNAL,
)

PRIVATE_BOT = ConsumerPrincipal(
    consumer_id="private-legal-assistant",
    tier=ConsumerTier.PRIVATE,
    clearance=ClearanceLevel.PUBLIC,
)


def _setup_services(db_file: Path) -> tuple[LawCommandService, LawQueryService]:
    init_sqlite_database(db_file).close()
    cmd = LawCommandService(lambda: SqliteUnitOfWork(db_file))
    qry = LawQueryService(lambda: SqliteUnitOfWork(db_file, read_only=True))
    return cmd, qry


def test_command_write_boundary_supersession_and_interleaved_history_chain(tmp_path: Path) -> None:
    cmd, qry = _setup_services(tmp_path / "app.sqlite")

    # Non-authority callers cannot enact or mutate laws
    enacted_old_cmd = EnactLawCommand(
        law_id="LAW-10-2007",
        law_number="Law 10/2007",
        title_ar="قانون الاستثمار رقم ١٠ لعام ٢٠٠٧",
        title_en="Investment Law 10/2007",
        year=2007,
        instrument_type=InstrumentType.PARLIAMENTARY_LAW,
        issuing_authority="People's Assembly",
        effective_from=date(2007, 1, 1),
        articles=(
            DraftArticleInput(
                article_number="1",
                text_ar="تخضع المشاريع لأحكام هذا القانون.",
                text_en="Projects are subject to this law.",
            ),
        ),
        domains=("investment",),
        implementing_entities=("ministry_of_economy",),
        occurred_at=_utc(2007, 1, 1),
    )

    with pytest.raises(UnauthorizedActionError):
        cmd.enact_law(enacted_old_cmd, MINISTRY_ECONOMY)
    with pytest.raises(UnauthorizedActionError):
        cmd.enact_law(enacted_old_cmd, PRIVATE_BOT)

    # 1. Enact Law 10/2007 via CENTRAL_ADMIN
    r_old = cmd.enact_law(enacted_old_cmd, CENTRAL_ADMIN)
    assert r_old.status == LawStatus.ACTIVE
    assert r_old.ledger_tip_seq == 1

    # 2. Enact unrelated Health Decree (creates interleaved global seq=2)
    cmd.enact_law(
        EnactLawCommand(
            law_id="PRES-DEC-50-2020",
            law_number="Decree 50/2020",
            title_ar="مرسوم صحي رقم ٥٠ لعام ٢٠٢٠",
            year=2020,
            instrument_type=InstrumentType.PRESIDENTIAL_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2020, 5, 1),
            domains=("health",),
            implementing_entities=("ministry_of_health",),
            occurred_at=_utc(2020, 5, 1),
        ),
        CENTRAL_ADMIN,
    )

    # 3. Enact Law 18/2021 superseding Law 10/2007 atomically
    r_new = cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-18-2021",
            law_number="Law 18/2021",
            title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
            title_en="Investment Law 18/2021",
            year=2021,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2021, 7, 1),
            supersedes_law_id="LAW-10-2007",
            domains=("investment", "tax"),
            implementing_entities=("ministry_of_economy", "ministry_of_finance"),
            articles=(
                DraftArticleInput(
                    article_number="14",
                    text_ar="المادة ١٤: إعفاء ضريبي لمدة ٥ سنوات.",
                    text_en="Article 14: 5-year tax exemption.",
                ),
                DraftArticleInput(
                    article_number="15",
                    text_ar="المادة ١٥: رسوم جمركية مخفضة.",
                    text_en="Article 15: Reduced customs duties.",
                ),
            ),
            occurred_at=_utc(2021, 7, 1),
        ),
        CENTRAL_ADMIN,
    )
    assert r_new.status == LawStatus.ACTIVE

    # Old law is ACTIVE in 2015, but REPLACED after 2021-07-01!
    old_2015 = qry.get_law_as_of("LAW-10-2007", as_of_date=date(2015, 1, 1))
    assert old_2015 is not None and old_2015.status_as_of == LawStatus.ACTIVE
    assert len(old_2015.articles) == 1

    old_2022 = qry.get_law_as_of("LAW-10-2007", as_of_date=date(2022, 1, 1))
    assert old_2022 is not None and old_2022.status_as_of == LawStatus.REPLACED
    assert old_2022.superseded_by_law_id == "LAW-18-2021"
    assert old_2022.articles == ()

    # Interleaved global WORM hash-chain verification succeeds on get_law_history
    hist_old = qry.get_law_history("LAW-10-2007")
    assert hist_old is not None
    assert hist_old.chain_verified is True
    assert len(hist_old.events) == 2  # seq=1 (created), seq=3 (replaced)
    assert any(rel.relation_type == RelationType.SUPERSEDES for rel in hist_old.relations)


def test_module_b_cascade_impact_checks_and_entity_change_feed(tmp_path: Path) -> None:
    cmd, qry = _setup_services(tmp_path / "impacts.sqlite")

    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-18-2021",
            law_number="Law 18/2021",
            title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
            year=2021,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2021, 7, 1),
            domains=("investment", "tax"),
            implementing_entities=("ministry_of_economy", "ministry_of_finance"),
            articles=(
                DraftArticleInput(article_number="14", text_ar="إعفاء ٥ سنوات."),
                DraftArticleInput(article_number="15", text_ar="إعفاء جمركي."),
            ),
            occurred_at=_utc(2021, 7, 1),
        ),
        CENTRAL_ADMIN,
    )

    # Also create an internal-only draft law to verify PRIVATE_BOT cannot see it via feed or impacts
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-77-2026",
            law_number="Draft Law 77/2026",
            title_ar="مشروع قانون سري",
            year=2026,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2027, 1, 1),
            initial_status=LawStatus.DRAFT,
            clearance_level=ClearanceLevel.GOV_INTERNAL,
            implementing_entities=("ministry_of_finance",),
            occurred_at=_utc(2026, 1, 1),
        ),
        CENTRAL_ADMIN,
    )

    # Ministry of Finance has an Administrative Decree implementing Art 14 (v1) and Art 15 (v1)
    mof_admin_decree_anchors = [
        CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=1),
        CitationRef(law_id="LAW-18-2021", article_number="15", pinned_version=1),
        CitationRef(law_id="LAW-77-2026"),
    ]

    initial_impacts = qry.check_citation_impacts(
        mof_admin_decree_anchors,
        as_of_date=date(2023, 1, 1),
        principal=PRIVATE_BOT,
    )
    assert initial_impacts[0].status == ImpactStatus.ALIGNED
    assert initial_impacts[1].status == ImpactStatus.ALIGNED
    # Restricted draft law invisible to PRIVATE_BOT -> NOT_FOUND
    assert initial_impacts[2].status == ImpactStatus.NOT_FOUND

    # Now Legislative Decree 9/2024 amends Art 14 and repeals Art 15 on 2024-03-15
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
        CENTRAL_ADMIN,
    )
    cmd.amend_article(
        AmendArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="14",
            new_text_ar="إعفاء ١٠ سنوات للمشاريع الصناعية.",
            amending_law_id="LEG-DECREE-9-2024",
            amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            occurred_at=_utc(2024, 3, 15),
        ),
        CENTRAL_ADMIN,
    )
    cmd.repeal_article(
        RepealArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="15",
            repealing_law_id="LEG-DECREE-9-2024",
            repealing_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            occurred_at=_utc(2024, 3, 15),
        ),
        CENTRAL_ADMIN,
    )

    # Ministry subscribes to changes since the LEG-DECREE-9-2024 enactment event (seq=2)
    feed_mof = qry.list_changes_since(
        2,
        entity_id="ministry_of_finance",
        principal=MINISTRY_ECONOMY,  # GOV_MINISTRY cannot see DRAFT LAW-77-2026 either!
    )
    assert len(feed_mof.events) == 2
    assert all(ev.law_id == "LAW-18-2021" for ev in feed_mof.events)
    assert feed_mof.next_seq == feed_mof.ledger_tip_seq

    # Batch cascade impact check immediately flags both Art 14 and Art 15 anchors!
    post_impacts = qry.check_citation_impacts(
        mof_admin_decree_anchors[:2],
        as_of_date=date(2024, 6, 1),
        principal=MINISTRY_ECONOMY,
    )
    assert post_impacts[0].status == ImpactStatus.AMENDED_SUPERIOR
    assert post_impacts[0].needs_legal_review is True
    assert post_impacts[0].affecting_law_id == "LEG-DECREE-9-2024"
    assert post_impacts[0].current_article_version == 2

    assert post_impacts[1].status == ImpactStatus.REPEALED_SUPERIOR
    assert post_impacts[1].needs_legal_review is True
    assert post_impacts[1].affecting_law_id == "LEG-DECREE-9-2024"

    # Suspend & verify SUSPENDED_SUPERIOR
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-2-2025",
            law_number="Law 2/2025",
            title_ar="القانون رقم ٢ لعام ٢٠٢٥",
            year=2025,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2025, 1, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("investment", "tax"),
            occurred_at=_utc(2025, 1, 1),
        ),
        CENTRAL_ADMIN,
    )
    cmd.transition_law(
        TransitionLawCommand(
            target_law_id="LAW-18-2021",
            action=LawAction.SUSPEND,
            effective_date=date(2025, 1, 1),
            acting_law_id="LAW-2-2025",
            acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
            occurred_at=_utc(2025, 1, 1),
        ),
        CENTRAL_ADMIN,
    )
    susp_impact_canonical = qry.verify_citation(
        CitationRef(law_id="LAW-18-2021", article_number="14", pinned_version=2),
        as_of_date=date(2025, 2, 1),
        principal=MINISTRY_ECONOMY,
    )
    assert susp_impact_canonical.status == ImpactStatus.SUSPENDED_SUPERIOR
    assert susp_impact_canonical.affecting_law_id == "LAW-2-2025"
