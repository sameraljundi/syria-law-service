"""Live Postgres tests: durable admin changes, exact copies, writer safety and time zones."""
from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from law_service.application import AmendArticleCommand, EnactLawCommand, TransitionLawCommand
from law_service.application.dtos import DraftArticleInput
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawAction,
    LawRelation,
    RelationType,
)
from law_service.infrastructure.persistence import (
    PostgresUnitOfWork,
    SqliteUnitOfWork,
    mirror_path_for,
)
from law_service.interfaces.http.dependencies import (
    build_mirrored_container,
    build_postgres_container,
    build_sqlite_container,
)

SERVER_URL = os.getenv("LAW_SERVICE_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not SERVER_URL, reason="LAW_SERVICE_TEST_POSTGRES_URL not set")

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
AS_OF = date(2026, 12, 24)
CENTRAL = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
    can_view_drafts=True,
)
TABLES = {
    "laws": "id",
    "law_suspensions": "law_id, effective_from",
    "law_articles": "law_id, article_number",
    "law_article_versions": "law_id, article_number, version",
    "law_relations": "source_law_id, target_law_id, relation_type",
    "law_aliases": "normalized_alias",
    "law_lifecycle_events": "seq",
}


@pytest.fixture
def pg_url():
    import psycopg2
    from psycopg2.extensions import make_dsn

    name = f"law_test_{uuid.uuid4().hex}"
    admin = psycopg2.connect(SERVER_URL)
    admin.autocommit = True
    admin.cursor().execute(f"CREATE DATABASE {name}")
    # A server outside UTC must not break the audit hashes
    admin.cursor().execute(f"ALTER DATABASE {name} SET timezone TO 'Asia/Damascus'")
    yield make_dsn(SERVER_URL, dbname=name)
    admin.cursor().execute(f"DROP DATABASE {name} WITH (FORCE)")
    admin.close()


def _enact(container, number: int, **extra) -> None:
    container.command_service.enact_law(
        EnactLawCommand(
            law_id=f"LAW-{number}-2000",
            law_number=f"Law {number}/2000",
            title_ar=f"قانون تجريبي {number}",
            year=2000,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2000, 1, 1),
            articles=(DraftArticleInput(article_number="1", text_ar="النص الأصلي"),),
            **extra,
        ),
        CENTRAL,
    )


def _amend(container, text: str = "النص المعدل") -> None:
    container.command_service.amend_article(
        AmendArticleCommand(
            target_law_id="LAW-1-2000",
            article_number="1",
            new_text_ar=text,
            amending_law_id="LAW-2-2000",
            amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
            effective_date=date(2020, 1, 1),
        ),
        CENTRAL,
    )


@pytest.fixture
def baseline(tmp_path: Path) -> Path:
    path = tmp_path / "baseline.sqlite"
    container = build_sqlite_container(path)
    _enact(container, 1, aliases=("القانون الأول",), keywords=("source:test",), domains=("tax", "labour"))
    _enact(container, 2, implementing_entities=("ministry_of_finance",))
    with container.uow_factory() as uow:
        uow.relations.add_relation(
            LawRelation(
                source_law_id="LAW-2-2000",
                target_law_id="LAW-1-2000",
                relation_type=RelationType.REFERS_TO,
                effective_date=date(2000, 1, 1),
                target_articles=("1",),
                note="unconfirmed link",
            )
        )
        uow.commit()
    return path


def _dump(path: Path) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(path)
    try:
        out = {}
        for table, order in TABLES.items():
            columns = [
                r[1] for r in conn.execute(f"PRAGMA table_info({table})")
                if r[1] not in ("id", "updated_at") or (table, r[1]) == ("laws", "id")
            ]
            out[table] = conn.execute(
                f"SELECT {', '.join(columns)} FROM {table} ORDER BY {order}"
            ).fetchall()
        return out
    finally:
        conn.close()


def _start(pg_url: str, baseline: Path):
    return build_mirrored_container(pg_url, baseline, migrations_dir=MIGRATIONS)


def _article_text(container) -> str:
    return container.query_service.get_article_as_of("LAW-1-2000", "1", AS_OF).text_ar


def test_first_start_loads_an_exact_copy(pg_url: str, baseline: Path, tmp_path: Path) -> None:
    _start(pg_url, baseline)
    # A baseline with a different history forces a full copy back out of Postgres
    other = tmp_path / "other" / "other.sqlite"
    _enact(build_sqlite_container(other), 9)
    _start(pg_url, other)
    assert _dump(mirror_path_for(other)) == _dump(baseline)


def test_admin_changes_survive_a_restart_with_a_fresh_disk(pg_url: str, baseline: Path) -> None:
    before = _dump(baseline)
    first = _start(pg_url, baseline)
    _amend(first)
    _enact(first, 3)
    first.command_service.transition_law(
        TransitionLawCommand(
            target_law_id="LAW-3-2000",
            action=LawAction.SUSPEND,
            effective_date=date(2021, 1, 1),
            acting_law_id="LAW-2-2000",
            acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
        ),
        CENTRAL,
    )
    assert _article_text(first) == "النص المعدل"
    after = _dump(mirror_path_for(baseline))
    assert _dump(baseline) == before, "the published baseline must never be modified"

    mirror_path_for(baseline).unlink()
    second = _start(pg_url, baseline)
    assert _article_text(second) == "النص المعدل"
    assert _dump(mirror_path_for(baseline)) == after
    summary = second.dashboard_service.summary(CENTRAL, as_of=AS_OF)
    assert summary.chain_verified and summary.total_laws == 3
    assert second.query_service.get_law_history("LAW-1-2000", CENTRAL).chain_verified


def test_failed_local_copy_is_retried_on_the_next_read(
    pg_url: str, baseline: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from law_service.infrastructure.persistence.postgres_mirror import PostgresMirror

    container = _start(pg_url, baseline)
    original = PostgresMirror._copy_changes
    monkeypatch.setattr(PostgresMirror, "_copy_changes", lambda *_: 1 / 0)
    _amend(container)
    with pytest.raises(ZeroDivisionError):
        _article_text(container)  # never answers from an outdated copy
    monkeypatch.setattr(PostgresMirror, "_copy_changes", original)
    assert _article_text(container) == "النص المعدل"


def test_simultaneous_changes_to_one_law_are_both_kept(pg_url: str, baseline: Path) -> None:
    _start(pg_url, baseline)
    first_loaded, second_started = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def change(action: str) -> None:
        try:
            if action == "suspend":
                first_loaded.wait(10)
                second_started.set()
            with PostgresUnitOfWork(pg_url) as uow:
                law = uow.laws.get_by_id("LAW-1-2000")
                if action == "amend":
                    first_loaded.set()
                    second_started.wait(10)
                    threading.Event().wait(0.5)  # give the other writer time to reach the lock
                    law.amend_article(
                        article_number="1",
                        new_text_ar="النص المعدل",
                        amending_law_id="LAW-2-2000",
                        amending_instrument=InstrumentType.PARLIAMENTARY_LAW,
                        effective_date=date(2020, 1, 1),
                        actor_id="a",
                        occurred_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    )
                else:
                    law.suspend(
                        acting_law_id="LAW-2-2000",
                        acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
                        effective_from=date(2021, 1, 1),
                        actor_id="b",
                        occurred_at=datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=3))),
                    )
                uow.laws.save(law)
                uow.commit()
        except BaseException as exc:  # noqa: BLE001 - reported by the main thread
            errors.append(exc)

    threads = [threading.Thread(target=change, args=(a,)) for a in ("amend", "suspend")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not errors

    direct = build_postgres_container(pg_url)
    with direct.read_uow_factory() as uow:
        law = uow.laws.get_by_id("LAW-1-2000")
    assert len(law.suspensions) == 1 and len(law.article_history("1")) == 2
    assert direct.query_service.get_law_history("LAW-1-2000", CENTRAL).chain_verified


def test_database_already_used_by_something_else_is_left_untouched(
    pg_url: str, baseline: Path
) -> None:
    import psycopg2

    conn = psycopg2.connect(pg_url)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("CREATE TABLE customers (id INTEGER)")
        with pytest.raises(RuntimeError, match="customers"):
            _start(pg_url, baseline)
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        assert cur.fetchall() == [("customers",)]
    conn.close()


def test_migrations_add_no_placeholder_laws(pg_url: str) -> None:
    import psycopg2

    from law_service.infrastructure.persistence.postgres_mirror import apply_postgres_migrations

    conn = psycopg2.connect(pg_url)
    apply_postgres_migrations(conn, MIGRATIONS)
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM laws")
        assert cur.fetchone()[0] == 0
    conn.close()


def test_read_only_sqlite_baseline_equals_postgres_law(pg_url: str, baseline: Path) -> None:
    _start(pg_url, baseline)
    with SqliteUnitOfWork(baseline, read_only=True) as local, PostgresUnitOfWork(
        pg_url, read_only=True
    ) as remote:
        ours, theirs = local.laws.get_by_id("LAW-1-2000"), remote.laws.get_by_id("LAW-1-2000")
        assert (ours.aliases, ours.keywords, ours.domains) == (
            theirs.aliases, theirs.keywords, theirs.domains
        )
        assert ours.all_article_versions() == theirs.all_article_versions()


def test_live_postgres_uow_roundtrip_and_rollback(pg_url: str, baseline: Path) -> None:
    _start(pg_url, baseline)
    with PostgresUnitOfWork(pg_url) as uow:
        law = uow.laws.get_by_id("LAW-1-2000")
        law.suspend(
            acting_law_id="LAW-2-2000",
            acting_instrument=InstrumentType.PARLIAMENTARY_LAW,
            effective_from=date(2021, 1, 1),
            actor_id="a",
            occurred_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        uow.laws.save(law)
        assert uow.laws.get_by_id("LAW-1-2000").suspensions
        uow.rollback()
    with PostgresUnitOfWork(pg_url, read_only=True) as uow:
        assert not uow.laws.get_by_id("LAW-1-2000").suspensions


def test_startup_log_names_the_database_and_login_but_not_the_password(
    pg_url: str, baseline: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _start(f"{pg_url} password=not-for-logs", baseline)
    assert "Connected to Postgres database law_test_" in caplog.text
    assert " as postgres" in caplog.text
    assert "not-for-logs" not in caplog.text


def test_recorded_release_id_is_refused(pg_url, baseline: Path, tmp_path: Path) -> None:
    from law_service.distribution import (
        SnapshotBuilder,
        SnapshotIntegrityError,
        generate_ed25519_keypair,
    )

    build_mirrored_container(pg_url, baseline, migrations_dir=MIGRATIONS)
    priv_pem, _ = generate_ed25519_keypair()
    builder = SnapshotBuilder(lambda: PostgresUnitOfWork(pg_url))
    builder.build(
        output_dir=tmp_path / "first",
        release_id="rel-1",
        private_key_pem=priv_pem,
        record_release_in_source=True,
    )
    with pytest.raises(SnapshotIntegrityError, match="already used"):
        builder.build(output_dir=tmp_path / "second", release_id="rel-1", private_key_pem=priv_pem)
