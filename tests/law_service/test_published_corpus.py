"""Published corpus: checksum gate, prebuilt vectors, and the dashboard's in-memory law cache."""
from __future__ import annotations

import importlib.util
import lzma
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from law_service.application import DashboardQueryService, EnactLawCommand
from law_service.application.dtos import DraftArticleInput
from law_service.domain import ConsumerPrincipal, ConsumerTier, InstrumentType
from law_service.infrastructure.published_corpus import (
    DATABASE_FILENAME,
    VECTORS_FILENAME,
    _file_sha256,
    load_published_vectors,
    prepare_published_corpus,
)
from law_service.interfaces.http import build_sqlite_container

REPO_ROOT = Path(__file__).resolve().parents[2]
CENTRAL = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    can_view_drafts=True,
)


def _seed(db_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "seed_demo_laws", REPO_ROOT / "scripts" / "seed_demo_laws.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.seed(db_path)


def _publish(tmp_path: Path) -> Path:
    source_db = tmp_path / "source.sqlite"
    _seed(source_db)
    published = tmp_path / "published"
    published.mkdir()
    (published / f"{DATABASE_FILENAME}.xz").write_bytes(lzma.compress(source_db.read_bytes()))
    (published / f"{DATABASE_FILENAME}.sha256").write_text(
        f"{_file_sha256(source_db)}  {DATABASE_FILENAME}\n"
    )
    return published


def _enact(container, law_id: str) -> None:
    container.command_service.enact_law(
        EnactLawCommand(
            law_id=law_id,
            law_number="Law 900/2020",
            title_ar="قانون تجريبي",
            year=2020,
            instrument_type=InstrumentType.PARLIAMENTARY_LAW,
            issuing_authority="People's Assembly",
            effective_from=date(2020, 1, 1),
            articles=(DraftArticleInput(article_number="1", text_ar="نص تجريبي"),),
        ),
        CENTRAL,
    )


def test_checksum_mismatch_stops_the_build(tmp_path: Path) -> None:
    published = _publish(tmp_path)
    (published / f"{DATABASE_FILENAME}.sha256").write_text("0" * 64)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        prepare_published_corpus(published, tmp_path / "out")
    assert not (tmp_path / "out" / DATABASE_FILENAME).exists()


def test_prebuilt_vectors_are_used_only_for_the_same_ledger_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    assert prepare_published_corpus(_publish(tmp_path), out) > 0
    container = build_sqlite_container(out / DATABASE_FILENAME)
    with container.read_uow_factory() as uow:
        tip = uow.ledger.get_tip()

    vectors = load_published_vectors(out / VECTORS_FILENAME, ledger_tip=tip)
    assert vectors is not None and vectors.size > 0
    assert load_published_vectors(out / VECTORS_FILENAME, ledger_tip=(tip[0] + 1, tip[1])) is None
    assert load_published_vectors(None, ledger_tip=tip) is None

    # The container starts from the prebuilt index without embedding the laws again
    monkeypatch.setenv("LAW_SERVICE_VECTORS_PATH", str(out / VECTORS_FILENAME))
    monkeypatch.setattr(
        "law_service.infrastructure.retrieval.NumpyVectorSearchAdapter.index_law",
        lambda *_: pytest.fail("laws were embedded again at startup"),
    )
    build_sqlite_container(out / DATABASE_FILENAME)


def test_cached_dashboard_matches_uncached_and_sees_new_laws(tmp_path: Path) -> None:
    db_path = tmp_path / "laws.sqlite"
    _seed(db_path)
    container = build_sqlite_container(db_path)
    cached = container.dashboard_service
    plain = DashboardQueryService(container.read_uow_factory)

    with sqlite3.connect(db_path) as conn:
        domains = [r[0] for r in conn.execute(
            "SELECT DISTINCT value FROM laws, json_each(domains_json)")]
        entities = [r[0] for r in conn.execute(
            "SELECT DISTINCT value FROM laws, json_each(implementing_entities)")]
    assert domains and entities

    def assert_same() -> None:
        for principal in (None, CENTRAL):
            assert cached.summary(principal) == plain.summary(principal)
            for drafts in (False, True):
                assert cached.list_catalog(principal, include_drafts=drafts) == plain.list_catalog(
                    principal, include_drafts=drafts
                )
            for name in domains:
                assert cached.list_catalog(principal, domain=name) == plain.list_catalog(
                    principal, domain=name
                )
            for name in entities:
                assert cached.entity_overview(principal, name) == plain.entity_overview(
                    principal, name
                )

    assert_same()
    before = cached.summary().total_laws
    _enact(container, "LAW-900-2020")
    assert cached.summary().total_laws == before + 1
    assert_same()
