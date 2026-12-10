"""Step 2 verification tests: Temporal persistence, DB overlap & WORM triggers, UoW rollback, and migration 006 DDL."""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from law_service.domain import (
    ArticleStatus,
    ArticleVersion,
    EffectiveRange,
    GraphCycleError,
    InstrumentType,
    Law,
    LawRelation,
    LawStatus,
    RelationType,
    UnauthorizedActionError,
    verify_event_chain,
)
from law_service.infrastructure.persistence import (
    PostgresUnitOfWork,
    SqliteUnitOfWork,
    init_sqlite_database,
)


def _utc(y: int, m: int, d: int, h: int = 10) -> datetime:
    return datetime(y, m, d, h, 0, 0, tzinfo=timezone.utc)


def _build_investment_law() -> Law:
    v1_art1 = ArticleVersion(
        law_id="LAW-18-2021",
        article_number="1",
        version=1,
        text_ar="المادة ١: يهدف هذا القانون إلى تشجيع الاستثمار.",
        text_en="Article 1: This law aims to encourage investment.",
        status=ArticleStatus.ACTIVE,
        effective_range=EffectiveRange(date(2021, 7, 1), None),
        enacted_by_law_id="LAW-18-2021",
    )
    v1_art14 = ArticleVersion(
        law_id="LAW-18-2021",
        article_number="14",
        version=1,
        text_ar="المادة ١٤: تعفى المشاريع الاستثمارية من الضرائب لمدة ٥ سنوات.",
        text_en="Article 14: Investment projects are exempt from taxes for 5 years.",
        status=ArticleStatus.ACTIVE,
        effective_range=EffectiveRange(date(2021, 7, 1), None),
        enacted_by_law_id="LAW-18-2021",
    )
    return Law.enact_or_draft(
        law_id="LAW-18-2021",
        law_number="Law 18/2021",
        title_ar="قانون الاستثمار رقم ١٨ لعام ٢٠٢١",
        title_en="Investment Law 18/2021",
        year=2021,
        instrument_type=InstrumentType.PARLIAMENTARY_LAW,
        issuing_authority="People's Assembly",
        effective_from=date(2021, 7, 1),
        initial_status=LawStatus.ACTIVE,
        articles=(v1_art1, v1_art14),
        domains=("investment", "tax"),
        implementing_entities=("ministry_of_economy", "ministry_of_finance"),
        aliases=("Syrian Investment Law", "قانون الاستثمار الجديد"),
        actor_id="official-gazette",
        occurred_at=_utc(2021, 7, 1),
    )


def test_atomic_amendment_point_in_time_reads_and_alias_resolution(tmp_path: Path) -> None:
    db_file = tmp_path / "national_laws.sqlite"
    init_sqlite_database(db_file).close()

    # 1. Initial enactment transaction
    with SqliteUnitOfWork(db_file) as uow:
        law = _build_investment_law()
        uow.laws.save(law)
        uow.commit()

    # 2. Amend Article 14 on 2024-03-15 + suspend/resume in 2025 + record DAG edge
    with SqliteUnitOfWork(db_file) as uow:
        loaded = uow.laws.get_by_id("LAW-18-2021")
        assert loaded is not None
        assert loaded.version == 1

        loaded.amend_article(
            article_number="14",
            new_text_ar="المادة ١٤ المعدلة: تعفى المشاريع الاستراتيجية لمدة ١٠ سنوات.",
            new_text_en="Article 14 (amended): Strategic projects are exempt for 10 years.",
            amending_law_id="LEG-DECREE-9-2024",
            amending_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_date=date(2024, 3, 15),
            actor_id="official-gazette",
            occurred_at=_utc(2024, 3, 15),
        )
        loaded.suspend(
            acting_law_id="PRES-DEC-2-2025",
            acting_instrument=InstrumentType.LEGISLATIVE_DECREE,
            effective_from=date(2025, 1, 1),
            actor_id="official-gazette",
            occurred_at=_utc(2025, 1, 1),
        )
        loaded.resume(
            acting_law_id="PRES-DEC-8-2025",
            acting_instrument=InstrumentType.LEGISLATIVE_DECREE,
            resume_date=date(2025, 4, 1),
            actor_id="official-gazette",
            occurred_at=_utc(2025, 4, 1),
        )

        uow.laws.save(loaded)
        uow.relations.add_relation(
            LawRelation(
                source_law_id="LEG-DECREE-9-2024",
                target_law_id="LAW-18-2021",
                relation_type=RelationType.AMENDS,
                effective_date=date(2024, 3, 15),
                target_articles=("14",),
            )
        )
        uow.commit()

    # 3. Rehydrate in fresh read UoW and verify 3+ historical `as_of` dates & hash chain
    with SqliteUnitOfWork(db_file, read_only=True) as uow:
        rehydrated = uow.laws.get_by_id("law-18-2021")
        assert rehydrated is not None
        assert rehydrated.version == 4

        # Date 1: Pre-effective (2021-05-01) -> SCHEDULED
        assert rehydrated.status_as_of(date(2021, 5, 1)) == LawStatus.SCHEDULED
        assert rehydrated.article_as_of("14", date(2021, 5, 1)) is None

        # Date 2: 2022-06-01 -> ACTIVE, Art 14 v1 (5 years)
        assert rehydrated.status_as_of(date(2022, 6, 1)) == LawStatus.ACTIVE
        art_2022 = rehydrated.article_as_of("14", date(2022, 6, 1))
        assert art_2022 is not None and art_2022.version == 1
        assert "٥ سنوات" in art_2022.text_ar

        # Date 3: 2024-06-01 -> MODIFIED, Art 14 v2 (10 years)
        assert rehydrated.status_as_of(date(2024, 6, 1)) == LawStatus.MODIFIED
        art_2024 = rehydrated.article_as_of("14", date(2024, 6, 1))
        assert art_2024 is not None and art_2024.version == 2
        assert "١٠ سنوات" in art_2024.text_ar

        # Date 4: 2025-02-15 -> SUSPENDED
        assert rehydrated.status_as_of(date(2025, 2, 15)) == LawStatus.SUSPENDED

        # Date 5: 2026-01-01 -> MODIFIED restored after resume
        assert rehydrated.status_as_of(date(2026, 1, 1)) == LawStatus.MODIFIED

        # Alias resolution (ASCII, Eastern Arabic digits, custom alias)
        assert uow.laws.resolve_alias("Law 18/2021") == "LAW-18-2021"
        assert uow.laws.resolve_alias("قانون ١٨ لعام ٢٠٢١") == "LAW-18-2021"
        assert uow.laws.resolve_alias("Syrian Investment Law") == "LAW-18-2021"

        # WORM hash chain integrity across all 4 persisted transactions/events
        events = uow.ledger.get_events_for_law("LAW-18-2021")
        assert len(events) == 4
        assert verify_event_chain(events) is True

        # FTS5 virtual table was automatically populated & updated via triggers
        fts_hits = uow.connection.execute(
            "SELECT law_id, article_number, version FROM law_article_versions_fts WHERE law_article_versions_fts MATCH 'الاستراتيجية'"
        ).fetchall()
        assert len(fts_hits) == 1
        assert (fts_hits[0]["law_id"], fts_hits[0]["article_number"], fts_hits[0]["version"]) == (
            "LAW-18-2021",
            "14",
            2,
        )


def test_db_level_overlap_and_worm_triggers_and_readonly_guard(tmp_path: Path) -> None:
    db_file = tmp_path / "triggers.sqlite"
    init_sqlite_database(db_file).close()

    with SqliteUnitOfWork(db_file) as uow:
        uow.laws.save(_build_investment_law())
        uow.commit()

    # 1. Direct raw SQL insertion of overlapping article version must be aborted by DB trigger
    raw_conn = sqlite3.connect(str(db_file))
    try:
        with pytest.raises(sqlite3.IntegrityError, match="Temporal overlap"):
            raw_conn.execute(
                """
                INSERT INTO law_article_versions (
                    law_id, article_number, version, text_ar, status,
                    effective_from, effective_to, enacted_by_law_id, content_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "LAW-18-2021",
                    "14",
                    99,
                    "نص متداخل",
                    "active",
                    "2023-01-01",
                    None,
                    "DECREE-1-2023",
                    "a" * 64,
                ),
            )

        # 2. Direct raw SQL UPDATE and DELETE on law_lifecycle_events must be aborted by WORM triggers
        with pytest.raises(sqlite3.IntegrityError, match="WORM violation"):
            raw_conn.execute("UPDATE law_lifecycle_events SET reason = 'tampered' WHERE seq = 1")
        with pytest.raises(sqlite3.IntegrityError, match="WORM violation"):
            raw_conn.execute("DELETE FROM law_lifecycle_events WHERE seq = 1")
    finally:
        raw_conn.close()

    # 3. Read-only snapshot UoW blocks any write attempt
    with SqliteUnitOfWork(db_file, read_only=True) as ro_uow:
        existing = ro_uow.laws.get_by_id("LAW-18-2021")
        assert existing is not None
        with pytest.raises(UnauthorizedActionError):
            ro_uow.laws.save(existing)
        with pytest.raises(UnauthorizedActionError):
            ro_uow.commit()


def test_entity_filtered_catalog_change_feed_and_transaction_rollback(tmp_path: Path) -> None:
    db_file = tmp_path / "rollback_and_feed.sqlite"
    init_sqlite_database(db_file).close()

    with SqliteUnitOfWork(db_file) as uow:
        uow.laws.save(_build_investment_law())
        health_decree = Law.enact_or_draft(
            law_id="DECREE-50-2024",
            law_number="Decree 50/2024",
            title_ar="مرسوم تنظيم المشافي رقم ٥٠ لعام ٢٠٢٤",
            year=2024,
            instrument_type=InstrumentType.PRESIDENTIAL_DECREE,
            issuing_authority="President of the Republic",
            effective_from=date(2024, 2, 1),
            initial_status=LawStatus.ACTIVE,
            domains=("health",),
            implementing_entities=("ministry_of_health",),
            actor_id="official-gazette",
            occurred_at=_utc(2024, 2, 1),
        )
        uow.laws.save(health_decree)
        uow.relations.add_relation(
            LawRelation(
                source_law_id="DECREE-50-2024",
                target_law_id="LAW-18-2021",
                relation_type=RelationType.REFERS_TO,
                effective_date=date(2024, 2, 1),
            )
        )
        uow.commit()

    # Verify entity filtering on laws & incremental change feed
    with SqliteUnitOfWork(db_file, read_only=True) as uow:
        fin_laws = uow.laws.list_laws(entity_id="ministry_of_finance")
        assert [l.id.value for l in fin_laws] == ["LAW-18-2021"]

        health_events = uow.ledger.list_events_since(0, entity_id="ministry_of_health")
        assert len(health_events) == 1
        assert health_events[0].law_id == "DECREE-50-2024"
        tip_before = uow.ledger.get_tip()
        assert tip_before[0] == 2

    # Mid-transaction error (cycle in relation graph) must rollback BOTH the new law AND its ledger event!
    with pytest.raises(GraphCycleError):
        with SqliteUnitOfWork(db_file) as uow:
            transient_law = Law.enact_or_draft(
                law_id="LAW-99-2026",
                law_number="Law 99/2026",
                title_ar="قانون تجريبي",
                year=2026,
                instrument_type=InstrumentType.PARLIAMENTARY_LAW,
                issuing_authority="People's Assembly",
                effective_from=date(2026, 1, 1),
                initial_status=LawStatus.ACTIVE,
                actor_id="official-gazette",
                occurred_at=_utc(2026, 1, 1),
            )
            uow.laws.save(transient_law)
            # Introduce illegal cycle: LAW-18-2021 -> DECREE-50-2024 while DECREE-50-2024 -> LAW-18-2021 exists
            uow.relations.add_relation(
                LawRelation(
                    source_law_id="LAW-18-2021",
                    target_law_id="DECREE-50-2024",
                    relation_type=RelationType.REFERS_TO,
                    effective_date=date(2026, 1, 1),
                )
            )
            uow.commit()

    with SqliteUnitOfWork(db_file, read_only=True) as uow:
        assert uow.laws.get_by_id("LAW-99-2026") is None
        assert uow.ledger.get_tip() == tip_before


def test_migration_006_ddl_structure_and_no_deleted_002_refs() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    migrations_dir = repo_root / "migrations"
    mig_006 = migrations_dir / "006_national_law_lifecycle.sql"
    assert mig_006.is_file()

    ddl = mig_006.read_text(encoding="utf-8")
    required_snippets = [
        'CREATE EXTENSION IF NOT EXISTS "btree_gist"',
        "ALTER TYPE law_status_enum ADD VALUE IF NOT EXISTS 'scheduled'",
        "ALTER TYPE law_status_enum ADD VALUE IF NOT EXISTS 'replaced'",
        "implementing_entities TEXT[]",
        "CREATE TABLE IF NOT EXISTS law_suspensions",
        "CREATE TABLE IF NOT EXISTS law_articles",
        "CREATE TABLE IF NOT EXISTS law_article_versions",
        "excl_article_version_no_overlap",
        "EXCLUDE USING gist",
        "CREATE TABLE IF NOT EXISTS law_relations",
        "CREATE TABLE IF NOT EXISTS law_aliases",
        "CREATE TABLE IF NOT EXISTS law_lifecycle_events",
        "trg_worm_law_lifecycle_events",
        "CREATE TABLE IF NOT EXISTS snapshot_releases",
    ]
    for snippet in required_snippets:
        assert snippet in ddl, f"Missing required DDL construct in 006: {snippet}"

    # Ensure balanced parentheses across migration 006 outside SQL string literals/comments
    lines_no_comments = "\n".join(
        line.split("--")[0] for line in ddl.splitlines()
    )
    # Note: '[)' half-open daterange literal contains one '[' and one ')' inside single quotes
    scrubbed_strings = lines_no_comments.replace("'[)'", "'RANGE_BOUNDS'")
    assert scrubbed_strings.count("(") == scrubbed_strings.count(")")

    # Zero dangling references to deleted 002_create_opportunities_table.sql across migrations/
    for path in migrations_dir.iterdir():
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            assert "002_create_opportunities_table.sql" not in content, (
                f"Dangling reference to deleted 002 migration in {path.name}"
            )


@pytest.mark.skipif(
    not os.getenv("LAW_SERVICE_TEST_POSTGRES_URL"),
    reason="LAW_SERVICE_TEST_POSTGRES_URL not set; skipping optional live Postgres test",
)
def test_optional_live_postgres_uow_roundtrip() -> None:
    pg_url = os.environ["LAW_SERVICE_TEST_POSTGRES_URL"]
    with PostgresUnitOfWork(pg_url) as uow:
        law = _build_investment_law()
        uow.laws.save(law)
        loaded = uow.laws.get_by_id("LAW-18-2021")
        assert loaded is not None
        assert loaded.article_as_of("14", date(2022, 1, 1)) is not None
        uow.rollback()
