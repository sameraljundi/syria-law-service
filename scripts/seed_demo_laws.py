#!/usr/bin/env python3
"""Seed deterministic demo legislative corpus (Module A) into SQLite for dashboard exploration.

All texts are demo fixtures illustrating lifecycle transitions (DRAFT, SCHEDULED, ACTIVE,
MODIFIED, SUSPENDED, REPLACED, CANCELLED), norm hierarchy, and entity impact detection.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.application import (  # noqa: E402
    AmendArticleCommand,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
    RepealArticleCommand,
    TransitionLawCommand,
)
from law_service.domain import (  # noqa: E402
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawAction,
    LawStatus,
)
from law_service.infrastructure.persistence import (  # noqa: E402
    SqliteUnitOfWork,
    init_sqlite_database,
)


def _utc(y: int, m: int, d: int, h: int = 10) -> datetime:
    return datetime(y, m, d, h, 0, 0, tzinfo=timezone.utc)


CENTRAL_AUTHORITY_DEMO = ConsumerPrincipal(
    consumer_id="official-gazette-demo",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    entity_id="central_legal_authority",
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)


def seed(db_path: Path, *, reset: bool = False) -> dict[str, Any]:
    """Populate `db_path` with demo national laws and lifecycle transitions.

    Returns a summary dict (`skipped`, `law_count`, `ledger_tip_seq`, `ledger_tip_hash`).
    """
    target = Path(db_path)
    if reset and target.exists():
        target.unlink()

    init_sqlite_database(target).close()

    with SqliteUnitOfWork(target, read_only=True) as ro_uow:
        existing_laws = ro_uow.laws.list_laws(include_drafts=True, limit=5)
        tip_seq, tip_hash = ro_uow.ledger.get_tip()
        if existing_laws and not reset:
            all_laws = ro_uow.laws.list_laws(include_drafts=True, limit=100_000)
            return {
                "skipped": True,
                "law_count": len(all_laws),
                "ledger_tip_seq": tip_seq,
                "ledger_tip_hash": tip_hash,
            }

    cmd = LawCommandService(lambda: SqliteUnitOfWork(target))
    p = CENTRAL_AUTHORITY_DEMO

    # 1. Constitution (rank 100)
    cmd.enact_law(
        EnactLawCommand(
            law_id="CONST-2012",
            law_number="Constitution 2012",
            title_ar="الدستور السوري لعام ٢٠١٢ (بيانات تجريبية)",
            title_en="[DEMO] Constitutional Framework 2012",
            year=2012,
            instrument_type=InstrumentType.CONSTITUTION,
            issuing_authority="Constitutional Referendum",
            effective_from=date(2012, 2, 27),
            initial_status=LawStatus.ACTIVE,
            domains=("constitutional", "general"),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] السيادة للشعب وسيادة القانون أساس الحكم.",
                    text_en="[DEMO] Sovereignty belongs to the people and the rule of law governs all authorities.",
                ),
                DraftArticleInput(
                    article_number="15",
                    text_ar="[تجريبي] الملكية الخاصة مصانة ولا تنزع إلا للمنفعة العامة وبمقابل عادل.",
                    text_en="[DEMO] Private property is protected and may only be expropriated for public benefit with fair compensation.",
                ),
            ),
            aliases=("Syrian Constitution 2012", "دستور ٢٠١٢"),
            occurred_at=_utc(2012, 2, 27),
            reason="Demo constitutional baseline",
        ),
        p,
    )

    # 2. Old Investment Law 10/2007 (will be superseded by LAW-18-2021)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-10-2007",
            law_number="Law 10/2007",
            title_ar="قانون الاستثمار رقم ١٠ لعام ٢٠٠٧ (بيانات تجريبية)",
            title_en="[DEMO] Investment Law 10/2007",
            year=2007,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2007, 1, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("investment",),
            implementing_entities=("ministry_of_economy",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تخضع المشاريع الاستثمارية لأحكام قانون الاستثمار لعام ٢٠٠٧.",
                    text_en="[DEMO] Investment projects are governed by the 2007 Investment Law framework.",
                ),
            ),
            aliases=("Investment Law 2007",),
            occurred_at=_utc(2007, 1, 1),
            reason="Demo legacy investment law",
        ),
        p,
    )

    # 3. Investment Law 18/2021 superseding Law 10/2007
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-18-2021",
            law_number="Law 18/2021",
            title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١ (بيانات تجريبية)",
            title_en="[DEMO] Investment Law 18/2021",
            year=2021,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2021, 7, 1),
            initial_status=LawStatus.ACTIVE,
            supersedes_law_id="LAW-10-2007",
            domains=("investment", "tax"),
            implementing_entities=(
                "ministry_of_economy",
                "ministry_of_finance",
                "syrian_investment_agency",
            ),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] يهدف هذا القانون إلى تنظيم وتطوير البيئة الاستثمارية.",
                    text_en="[DEMO] This law aims to regulate and modernize the national investment environment.",
                ),
                DraftArticleInput(
                    article_number="14",
                    text_ar="[تجريبي] تعفى المشاريع الاستثمارية المرخصة من ضريبة الدخل لمدة 5 سنوات.",
                    text_en="[DEMO] Licensed investment projects receive a 5 years income tax exemption.",
                ),
                DraftArticleInput(
                    article_number="15",
                    text_ar="[تجريبي] تخفض الرسوم الجمركية على خطوط الإنتاج بنسبة خمسين بالمئة.",
                    text_en="[DEMO] Customs duties on industrial production lines are reduced by fifty percent.",
                ),
            ),
            aliases=("Syrian Investment Law", "قانون الاستثمار الجديد"),
            occurred_at=_utc(2021, 7, 1),
            reason="Demo Investment Law 18/2021 replacing Law 10/2007",
        ),
        p,
    )

    # 4. Legislative Decree 9/2024 amending LAW-18-2021 Art 14 & repealing Art 15
    cmd.enact_law(
        EnactLawCommand(
            law_id="LEG-DECREE-9-2024",
            law_number="Legislative Decree 9/2024",
            title_ar="المرسوم التشريعي رقم ٩ لعام ٢٠٢٤ (بيانات تجريبية)",
            title_en="[DEMO] Legislative Decree 9/2024 Amending Investment Incentives",
            year=2024,
            instrument_type=InstrumentType.LEGISLATIVE_DECREE,
            issuing_authority="President (Legislative Power)",
            effective_from=date(2024, 3, 15),
            initial_status=LawStatus.ACTIVE,
            domains=("investment", "tax"),
            implementing_entities=("ministry_of_finance",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تعدل المادة ١٤ وتلغى المادة ١٥ من قانون الاستثمار رقم ١٨ لعام ٢٠٢١.",
                    text_en="[DEMO] Amends Article 14 and repeals Article 15 of Investment Law 18/2021.",
                ),
            ),
            occurred_at=_utc(2024, 3, 15),
            reason="Demo amending legislative decree",
        ),
        p,
    )
    cmd.amend_article(
        AmendArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="14",
            new_text_ar="[تجريبي] تعفى المشاريع الاستثمارية الاستراتيجية المرخصة من ضريبة الدخل لمدة 10 سنوات كاملة.",
            new_text_en="[DEMO] Licensed strategic investment projects receive a full 10 years income tax exemption.",
            amending_law_id="LEG-DECREE-9-2024",
            amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            amendment_note="Extended tax exemption from 5 years to 10 years for strategic projects",
            occurred_at=_utc(2024, 3, 15, 11),
        ),
        p,
    )
    cmd.repeal_article(
        RepealArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="15",
            repealing_law_id="LEG-DECREE-9-2024",
            repealing_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            reason="Repealed overlapping customs tariff exemption under Decree 9/2024",
            occurred_at=_utc(2024, 3, 15, 12),
        ),
        p,
    )

    # 5. Income Tax Law 24/2010 + suspension & resumption decrees
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-24-2010",
            law_number="Law 24/2010",
            title_ar="قانون ضريبة الدخل رقم ٢٤ لعام ٢٠١٠ (بيانات تجريبية)",
            title_en="[DEMO] Income Tax Law 24/2010",
            year=2010,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2010, 1, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("tax", "financial"),
            implementing_entities=("ministry_of_finance",),
            articles=(
                DraftArticleInput(
                    article_number="3",
                    text_ar="[تجريبي] تفرض ضريبة الدخل التصاعدية على الأرباح الصافية للشركات.",
                    text_en="[DEMO] Progressive income tax applies to net corporate profits.",
                ),
            ),
            occurred_at=_utc(2010, 1, 1),
            reason="Demo income tax statute",
        ),
        p,
    )
    cmd.enact_law(
        EnactLawCommand(
            law_id="LEG-DECREE-2-2025",
            law_number="Legislative Decree 2/2025",
            title_ar="المرسوم التشريعي رقم ٢ لعام ٢٠٢٥ بتعليق الضريبة (بيانات تجريبية)",
            title_en="[DEMO] Legislative Decree 2/2025 Temporary Tax Suspension",
            year=2025,
            instrument_type=InstrumentType.LEGISLATIVE_DECREE,
            issuing_authority="President (Legislative Power)",
            effective_from=date(2025, 1, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("tax",),
            implementing_entities=("ministry_of_finance",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] يعلق العمل بقانون ضريبة الدخل رقم ٢٤ لعام ٢٠١٠ مؤقتاً.",
                    text_en="[DEMO] Temporarily suspends Income Tax Law 24/2010.",
                ),
            ),
            occurred_at=_utc(2025, 1, 1),
            reason="Demo temporary suspension decree",
        ),
        p,
    )
    cmd.enact_law(
        EnactLawCommand(
            law_id="LEG-DECREE-8-2025",
            law_number="Legislative Decree 8/2025",
            title_ar="المرسوم التشريعي رقم ٨ لعام ٢٠٢٥ بإعادة السريان (بيانات تجريبية)",
            title_en="[DEMO] Legislative Decree 8/2025 Tax Law Resumption",
            year=2025,
            instrument_type=InstrumentType.LEGISLATIVE_DECREE,
            issuing_authority="President (Legislative Power)",
            effective_from=date(2025, 6, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("tax",),
            implementing_entities=("ministry_of_finance",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] يعاد العمل بأحكام قانون ضريبة الدخل رقم ٢٤ لعام ٢٠١٠.",
                    text_en="[DEMO] Resumes enforcement of Income Tax Law 24/2010.",
                ),
            ),
            occurred_at=_utc(2025, 6, 1),
            reason="Demo resumption decree",
        ),
        p,
    )
    cmd.transition_law(
        TransitionLawCommand(
            target_law_id="LAW-24-2010",
            action=LawAction.SUSPEND,
            effective_date=date(2025, 1, 1),
            acting_law_id="LEG-DECREE-2-2025",
            acting_instrument=InstrumentType.LEGISLATIVE_DECREE,
            reason="Temporary tax relief suspension during H1 2025",
            occurred_at=_utc(2025, 1, 1, 12),
        ),
        p,
    )
    cmd.transition_law(
        TransitionLawCommand(
            target_law_id="LAW-24-2010",
            action=LawAction.RESUME,
            effective_date=date(2025, 6, 1),
            acting_law_id="LEG-DECREE-8-2025",
            acting_instrument=InstrumentType.LEGISLATIVE_DECREE,
            reason="Resumed collection under Decree 8/2025",
            occurred_at=_utc(2025, 6, 1, 12),
        ),
        p,
    )

    # 6. Presidential Decree 50/2020 (Health)
    cmd.enact_law(
        EnactLawCommand(
            law_id="PRES-DEC-50-2020",
            law_number="Presidential Decree 50/2020",
            title_ar="المرسوم الرئاسي رقم ٥٠ لعام ٢٠٢٠ لتنظيم المشافي (بيانات تجريبية)",
            title_en="[DEMO] Presidential Decree 50/2020 Hospital Accreditation",
            year=2020,
            instrument_type=InstrumentType.PRESIDENTIAL_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2020, 5, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("health", "administrative"),
            implementing_entities=("ministry_of_health",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تخضع المشافي العامة والخاصة لمعايير الاعتماد الوطنية.",
                    text_en="[DEMO] Public and private hospitals must satisfy national accreditation standards.",
                ),
            ),
            occurred_at=_utc(2020, 5, 1),
            reason="Demo health decree",
        ),
        p,
    )

    # 7. Presidential Decree 40/2025 (GOV_INTERNAL clearance)
    cmd.enact_law(
        EnactLawCommand(
            law_id="PRES-DEC-40-2025",
            law_number="Presidential Decree 40/2025",
            title_ar="المرسوم الرئاسي رقم ٤٠ لعام ٢٠٢٥ لأمن الشبكات الحكومية (بيانات تجريبية)",
            title_en="[DEMO] Presidential Decree 40/2025 Sovereign Network Security",
            year=2025,
            instrument_type=InstrumentType.PRESIDENTIAL_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2025, 1, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("administrative", "communications"),
            implementing_entities=("ministry_of_communications",),
            clearance_level=ClearanceLevel.GOV_INTERNAL,
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تلتزم الجهات الحكومية بمعايير التشفير السيادي للبنية الرقمية.",
                    text_en="[DEMO] Government entities must enforce sovereign encryption standards on internal networks.",
                ),
            ),
            occurred_at=_utc(2025, 1, 1),
            reason="Demo gov-internal security decree",
        ),
        p,
    )

    # 8. Cabinet Resolution 12/2023 + cancelling Cabinet Resolution 20/2025
    cmd.enact_law(
        EnactLawCommand(
            law_id="CAB-RES-12-2023",
            law_number="Cabinet Resolution 12/2023",
            title_ar="قرار مجلس الوزراء رقم ١٢ لعام ٢٠٢٣ للرسوم الجمركية (بيانات تجريبية)",
            title_en="[DEMO] Cabinet Resolution 12/2023 Customs Procedures",
            year=2023,
            instrument_type=InstrumentType.CABINET_RESOLUTION,
            issuing_authority="Council of Ministers",
            effective_from=date(2023, 2, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("commercial", "tax"),
            implementing_entities=("customs_authority", "ministry_of_finance"),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تطبق الرسوم الجمركية وفق الجدول رقم ١ لعام ٢٠٢٣.",
                    text_en="[DEMO] Customs tariffs apply under Schedule 1 of 2023.",
                ),
            ),
            occurred_at=_utc(2023, 2, 1),
            reason="Demo 2023 customs resolution",
        ),
        p,
    )
    cmd.enact_law(
        EnactLawCommand(
            law_id="CAB-RES-20-2025",
            law_number="Cabinet Resolution 20/2025",
            title_ar="قرار مجلس الوزراء رقم ٢٠ لعام ٢٠٢٥ بإلغاء القرار ١٢ (بيانات تجريبية)",
            title_en="[DEMO] Cabinet Resolution 20/2025 Repealing Resolution 12/2023",
            year=2025,
            instrument_type=InstrumentType.CABINET_RESOLUTION,
            issuing_authority="Council of Ministers",
            effective_from=date(2025, 9, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("commercial", "tax"),
            implementing_entities=("customs_authority", "ministry_of_finance"),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] يلغى قرار مجلس الوزراء رقم ١٢ لعام ٢٠٢٣ اعتباراً من ٢٠٢٥/٩/١.",
                    text_en="[DEMO] Repeals Cabinet Resolution 12/2023 effective 2025-09-01.",
                ),
            ),
            occurred_at=_utc(2025, 9, 1),
            reason="Demo customs overhaul resolution",
        ),
        p,
    )
    cmd.transition_law(
        TransitionLawCommand(
            target_law_id="CAB-RES-12-2023",
            action=LawAction.CANCEL,
            effective_date=date(2025, 9, 1),
            acting_law_id="CAB-RES-20-2025",
            acting_instrument=InstrumentType.CABINET_RESOLUTION,
            reason="Cancelled by Cabinet Resolution 20/2025",
            occurred_at=_utc(2025, 9, 1, 12),
        ),
        p,
    )

    # 9. National Regulation 4/2024 (Data Protection)
    cmd.enact_law(
        EnactLawCommand(
            law_id="REG-4-2024",
            law_number="Regulation 4/2024",
            title_ar="اللائحة الوطنية لحماية البيانات رقم ٤ لعام ٢٠٢٤ (بيانات تجريبية)",
            title_en="[DEMO] National Regulation 4/2024 Data Protection",
            year=2024,
            instrument_type=InstrumentType.NATIONAL_REGULATION,
            issuing_authority="National Telecom Regulatory Authority",
            effective_from=date(2024, 4, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("administrative", "communications"),
            implementing_entities=("ministry_of_communications",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تلتزم المنصات بحماية بيانات المواطنين ضمن السجل الوطني.",
                    text_en="[DEMO] Platforms must protect citizen data within the national registry.",
                ),
            ),
            occurred_at=_utc(2024, 4, 1),
            reason="Demo data protection regulation",
        ),
        p,
    )

    # 10. Scheduled Law 5/2026 (future effective date 2027-01-01)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-5-2026",
            law_number="Law 5/2026",
            title_ar="قانون التجارة الإلكترونية رقم ٥ لعام ٢٠٢٦ (بيانات تجريبية)",
            title_en="[DEMO] Digital Commerce Law 5/2026 (Scheduled)",
            year=2026,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2027, 1, 1),
            initial_status=LawStatus.SCHEDULED,
            domains=("commercial", "investment"),
            implementing_entities=("ministry_of_economy",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي] تنظم العقود والتوقيعات الإلكترونية بموجب هذا القانون اعتباراً من ٢٠٢٧.",
                    text_en="[DEMO] Electronic contracts and signatures enter into force under this law starting 2027.",
                ),
            ),
            occurred_at=_utc(2026, 10, 1),
            reason="Demo scheduled law awaiting entry into force",
        ),
        p,
    )

    # 11. Draft Law 88/2027 (visible only to central_authority with include_drafts=true)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-88-2027",
            law_number="Draft Law 88/2027",
            title_ar="مشروع قانون الموازنة التقديرية لعام ٢٠٢٧ (مسودة تجريبية)",
            title_en="[DEMO] Draft Fiscal Budget Bill 88/2027",
            year=2027,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2027, 3, 1),
            initial_status=LawStatus.DRAFT,
            domains=("tax", "financial"),
            implementing_entities=("ministry_of_finance",),
            articles=(
                DraftArticleInput(
                    article_number="1",
                    text_ar="[تجريبي - مسودة] مسودة أولية قيد المراجعة التشريعية.",
                    text_en="[DEMO - DRAFT] Initial legislative draft under committee review.",
                ),
            ),
            occurred_at=_utc(2026, 11, 1),
            reason="Demo unpublished draft bill",
        ),
        p,
    )

    with SqliteUnitOfWork(target, read_only=True) as ro_uow:
        all_laws = ro_uow.laws.list_laws(include_drafts=True, limit=100_000)
        tip_seq, tip_hash = ro_uow.ledger.get_tip()
        return {
            "skipped": False,
            "law_count": len(all_laws),
            "ledger_tip_seq": tip_seq,
            "ledger_tip_hash": tip_hash,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed demo national laws into SQLite.")
    parser.add_argument(
        "--db",
        default="data/national_law_service.sqlite",
        help="Path to SQLite database file",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete and recreate SQLite database before seeding",
    )
    args = parser.parse_args(argv)

    result = seed(Path(args.db), reset=bool(args.reset))
    if result["skipped"]:
        print(
            f"Database already seeded ({result['law_count']} laws, ledger tip #{result['ledger_tip_seq']}); skipping."
        )
    else:
        print(
            f"Seeded {result['law_count']} demo laws/decrees into {args.db} "
            f"(ledger tip #{result['ledger_tip_seq']} {result['ledger_tip_hash'][:12]}…)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
