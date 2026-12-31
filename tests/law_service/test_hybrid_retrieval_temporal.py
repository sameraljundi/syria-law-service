"""Step 3 verification tests: Temporal-first hybrid search, bilingual citation fast-path, and norm-hierarchy RRF."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from law_service.application import (
    AmendArticleCommand,
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
    LawQueryService,
    TransitionLawCommand,
)
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawAction,
    LawSearchFilter,
    LawStatus,
)
from law_service.infrastructure.persistence import (
    SqliteUnitOfWork,
    init_sqlite_database,
)
from law_service.infrastructure.retrieval import (
    DeterministicHashEmbedder,
    NumpyVectorSearchAdapter,
    SqliteFtsSearchAdapter,
    parse_citations,
)


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 11, 0, 0, tzinfo=timezone.utc)


CENTRAL_ADMIN = ConsumerPrincipal(
    consumer_id="official-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)


def _build_hybrid_stack(db_file: Path) -> tuple[LawCommandService, LawQueryService, NumpyVectorSearchAdapter]:
    init_sqlite_database(db_file).close()
    embedder = DeterministicHashEmbedder(dimension=128)
    vectors = NumpyVectorSearchAdapter(dimension=128)
    lexical = SqliteFtsSearchAdapter(lambda: SqliteUnitOfWork(db_file, read_only=True))

    cmd = LawCommandService(
        lambda: SqliteUnitOfWork(db_file),
        on_law_mutated=lambda law: vectors.index_law(law, embedder),
    )
    qry = LawQueryService(
        lambda: SqliteUnitOfWork(db_file, read_only=True),
        lexical_search=lexical,
        vector_search=vectors,
        embedder=embedder,
    )
    return cmd, qry, vectors


def test_bilingual_citation_parser_handles_arabic_and_english_variants() -> None:
    ar_parsed = parse_citations("ما هو نص قانون ١٨ لعام ٢٠٢١ المادة ١٤ مكرر؟")
    assert len(ar_parsed) == 1
    assert ar_parsed[0].number == "18"
    assert ar_parsed[0].year == 2021
    assert ar_parsed[0].article_number == "14-bis"

    en_parsed = parse_citations("Explain Law 18/2021 Art. 14 tax incentives")
    assert len(en_parsed) == 1
    assert en_parsed[0].law_id_hint == "LAW-18-2021"
    assert en_parsed[0].article_number == "14"

    dec_parsed = parse_citations("المرسوم التشريعي رقم ٩ لعام ٢٠٢٤ المادة ٣")
    assert len(dec_parsed) == 1
    assert dec_parsed[0].number == "9"
    assert dec_parsed[0].year == 2024
    assert dec_parsed[0].article_number == "3"


def test_temporal_exclusion_of_repealed_and_superseded_articles_across_dates(tmp_path: Path) -> None:
    cmd, qry, vectors = _build_hybrid_stack(tmp_path / "hybrid.sqlite")

    # 1. Enact Law 11/2011 (later repealed on 2021-07-01)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-11-2011",
            law_number="Law 11/2011",
            title_ar="قانون الاستثمار القديم رقم ١١ لعام ٢٠١١",
            title_en="Old Investment Law 11/2011",
            year=2011,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2011, 1, 1),
            domains=("investment",),
            articles=(
                DraftArticleInput(
                    article_number="5",
                    text_ar="حوافز استثمارية للصناعات التحويلية القديمة.",
                    text_en="Investment incentives for legacy manufacturing industries.",
                ),
            ),
            occurred_at=_utc(2011, 1, 1),
        ),
        CENTRAL_ADMIN,
    )

    # 2. Enact Law 18/2021 effective 2021-07-01 and repeal Law 11/2011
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
            domains=("investment", "tax"),
            implementing_entities=("ministry_of_economy",),
            articles=(
                DraftArticleInput(
                    article_number="14",
                    text_ar="تمنح المشاريع الاستثمارية إعفاء ضريبيا لمدة خمس سنوات.",
                    text_en="Investment projects receive a five year tax exemption.",
                ),
            ),
            occurred_at=_utc(2021, 7, 1),
        ),
        CENTRAL_ADMIN,
    )
    cmd.transition_law(
        TransitionLawCommand(
            target_law_id="LAW-11-2011",
            action=LawAction.CANCEL,
            effective_date=date(2021, 7, 1),
            acting_law_id="LAW-18-2021",
            acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
            occurred_at=_utc(2021, 7, 1),
        ),
        CENTRAL_ADMIN,
    )

    # 3. Amend Law 18/2021 Art 14 on 2024-03-15 (5 years -> 10 years)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LEG-DECREE-9-2024",
            law_number="Legislative Decree 9/2024",
            title_ar="المرسوم التشريعي رقم ٩ لعام ٢٠٢٤",
            year=2024,
            instrument_type=InstrumentType.LEGISLATIVE_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2024, 3, 15),
            domains=("investment", "tax"),
            occurred_at=_utc(2024, 3, 15),
        ),
        CENTRAL_ADMIN,
    )
    cmd.amend_article(
        AmendArticleCommand(
            target_law_id="LAW-18-2021",
            article_number="14",
            new_text_ar="تمنح المشاريع الاستثمارية إعفاء ضريبيا لمدة عشر سنوات كاملة.",
            new_text_en="Investment projects receive a full ten year tax exemption.",
            amending_law_id="LEG-DECREE-9-2024",
            amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            occurred_at=_utc(2024, 3, 15),
        ),
        CENTRAL_ADMIN,
    )

    # (a) Search on 2026-06-01 (today): repealed LAW-11-2011 and superseded Art 14 v1 MUST NOT appear!
    hits_2026 = qry.search_laws(
        LawSearchFilter(query="investment incentives tax exemption إعفاء ضريبيا", as_of_date=date(2026, 6, 1))
    )
    assert len(hits_2026) >= 1
    assert all(h.law_id != "LAW-11-2011" for h in hits_2026)
    top_2026 = hits_2026[0]
    assert top_2026.law_id == "LAW-18-2021"
    assert top_2026.article_number == "14"
    assert top_2026.article_version == 2
    assert "عشر سنوات" in top_2026.snippet_ar

    # (b) Historical search on 2022-01-01: Art 14 MUST be v1 ("خمس سنوات"), LAW-11-2011 still excluded!
    hits_2022 = qry.search_laws(
        LawSearchFilter(query="إعفاء ضريبيا المشاريع الاستثمارية", as_of_date=date(2022, 1, 1))
    )
    assert len(hits_2022) == 1
    assert hits_2022[0].law_id == "LAW-18-2021"
    assert hits_2022[0].article_version == 1
    assert "خمس سنوات" in hits_2022[0].snippet_ar

    # (c) Historical search on 2015-06-01: LAW-11-2011 WAS active, LAW-18-2021 did not exist yet!
    hits_2015 = qry.search_laws(
        LawSearchFilter(query="manufacturing investment incentives حوافز استثمارية", as_of_date=date(2015, 6, 1))
    )
    assert [h.law_id for h in hits_2015] == ["LAW-11-2011"]
    assert hits_2015[0].status_as_of == LawStatus.ACTIVE

    # (d) Exact Arabic & English citation fast-path
    exact_ar = qry.search_laws(
        LawSearchFilter(query="قانون 18 لعام 2021 المادة 14", as_of_date=date(2026, 6, 1))
    )
    assert exact_ar[0].law_id == "LAW-18-2021"
    assert exact_ar[0].article_number == "14"
    assert "exact" in exact_ar[0].match_sources

    exact_en = qry.search_laws(
        LawSearchFilter(query="Law 18/2021 Art. 14", as_of_date=date(2026, 6, 1))
    )
    assert exact_en[0].law_id == "LAW-18-2021"
    assert exact_en[0].article_number == "14"
    assert "exact" in exact_en[0].match_sources

    # (e) Offline `.npz` vector bundle roundtrip works without pickle
    npz_path = tmp_path / "embeddings.npz"
    vectors.save_npz(npz_path)
    reloaded = NumpyVectorSearchAdapter.load_npz(npz_path)
    assert reloaded.size == vectors.size


def test_superior_constitutional_and_statutory_norms_outrank_lower_regulations(tmp_path: Path) -> None:
    cmd, qry, _ = _build_hybrid_stack(tmp_path / "hierarchy.sqlite")

    shared_text_ar = "تلتزم كافة الجهات العامة بحماية البيانات السيادية للمواطنين."
    shared_text_en = "All public entities must protect sovereign citizen data."

    # Enact lower-rank National Regulation (rank=60) FIRST
    cmd.enact_law(
        EnactLawCommand(
            law_id="REG-4-2024",
            law_number="Regulation 4/2024",
            title_ar="لائحة حماية البيانات السيادية",
            title_en="Sovereign Data Protection Regulation",
            year=2024,
            instrument_type=InstrumentType.NATIONAL_REGULATION,
            issuing_authority="National Telecom Authority",
            effective_from=date(2024, 1, 1),
            domains=("administrative",),
            articles=(DraftArticleInput(article_number="1", text_ar=shared_text_ar, text_en=shared_text_en),),
            occurred_at=_utc(2024, 1, 1),
        ),
        CENTRAL_ADMIN,
    )

    # Enact Presidential Decree (rank=80)
    cmd.enact_law(
        EnactLawCommand(
            law_id="PRES-DEC-7-2024",
            law_number="Decree 7/2024",
            title_ar="مرسوم حماية البيانات السيادية",
            title_en="Sovereign Data Protection Decree",
            year=2024,
            instrument_type=InstrumentType.PRESIDENTIAL_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2024, 1, 1),
            domains=("administrative",),
            articles=(DraftArticleInput(article_number="1", text_ar=shared_text_ar, text_en=shared_text_en),),
            occurred_at=_utc(2024, 1, 1),
        ),
        CENTRAL_ADMIN,
    )

    # Enact Parliamentary Law (rank=90)
    cmd.enact_law(
        EnactLawCommand(
            law_id="LAW-12-2024",
            law_number="Law 12/2024",
            title_ar="قانون حماية البيانات السيادية",
            title_en="Sovereign Data Protection Law",
            year=2024,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2024, 1, 1),
            domains=("administrative",),
            articles=(DraftArticleInput(article_number="1", text_ar=shared_text_ar, text_en=shared_text_en),),
            occurred_at=_utc(2024, 1, 1),
        ),
        CENTRAL_ADMIN,
    )

    # Enact Constitutional provision (rank=100)
    cmd.enact_law(
        EnactLawCommand(
            law_id="CONST-2012",
            law_number="Constitution 2012",
            title_ar="دستور حماية البيانات السيادية",
            title_en="Constitutional Data Protection",
            year=2012,
            instrument_type=InstrumentType.CONSTITUTION,
            issuing_authority="Constitutional Referendum",
            effective_from=date(2012, 2, 27),
            domains=("administrative", "constitutional"),
            articles=(DraftArticleInput(article_number="1", text_ar=shared_text_ar, text_en=shared_text_en),),
            occurred_at=_utc(2012, 2, 27),
        ),
        CENTRAL_ADMIN,
    )

    hits = qry.search_laws(
        LawSearchFilter(
            query="protect sovereign citizen data حماية البيانات السيادية",
            as_of_date=date(2025, 1, 1),
            limit=10,
        )
    )
    assert [h.law_id for h in hits] == [
        "CONST-2012",
        "LAW-12-2024",
        "PRES-DEC-7-2024",
        "REG-4-2024",
    ]
    assert hits[0].score > hits[1].score > hits[2].score > hits[3].score
