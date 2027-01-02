"""Unconfirmed repeal evidence is disclosed without changing any law's stored status."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from law_service.application import EnactLawCommand
from law_service.application.dtos import DraftArticleInput
from law_service.domain import (
    CitationRef,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    ImpactStatus,
    InstrumentType,
    LawRelation,
    LawSearchFilter,
    LawStatus,
    RelationType,
)
from law_service.interfaces.http import build_sqlite_container, create_app
from law_service.sdk.http_adapter import HttpNationalLawAdapter

TODAY = date(2026, 12, 24)
UNCONFIRMED = "unconfirmed ingested amendment/repeal/reference link"
CENTRAL = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
)


@pytest.fixture
def container(tmp_path: Path):
    built = build_sqlite_container(tmp_path / "laws.sqlite")

    def enact(number: int, year: int, **extra) -> None:
        built.command_service.enact_law(
            EnactLawCommand(
                law_id=f"LAW-{number}-{year}",
                law_number=f"Law {number}/{year}",
                title_ar=f"قانون تجريبي {number}",
                year=year,
                instrument_type=InstrumentType.PARLIAMENTARY_LAW,
                issuing_authority="People's Assembly",
                effective_from=date(year, 1, 1),
                articles=(DraftArticleInput(article_number="1", text_ar="نص تجريبي"),),
                **extra,
            ),
            CENTRAL,
        )

    enact(1, 1959, keywords=("source_status:not_in_force",))
    enact(2, 1960)
    enact(3, 1961)
    enact(4, 1962)
    enact(10, 2010)
    enact(11, 2011, clearance_level=ClearanceLevel.GOV_INTERNAL)
    with built.uow_factory() as uow:
        for source, target, kind, note in (
            ("LAW-10-2010", "LAW-1-1959", RelationType.REPEALS, UNCONFIRMED),
            ("LAW-11-2011", "LAW-2-1960", RelationType.REPEALS, UNCONFIRMED),
            ("LAW-10-2010", "LAW-3-1961", RelationType.AMENDS, UNCONFIRMED),
            ("LAW-10-2010", "LAW-4-1962", RelationType.REPEALS, "confirmed by the authority"),
        ):
            uow.relations.add_relation(
                LawRelation(
                    source_law_id=source,
                    target_law_id=target,
                    relation_type=kind,
                    effective_date=date(int(source[-4:]), 1, 1),
                    note=note,
                )
            )
        uow.commit()
    return built


def _notice(container, law_id: str, as_of: date = TODAY, principal=None):
    return container.query_service.get_law_as_of(law_id, as_of, principal).repeal_notice


def test_notice_covers_links_and_source_status_but_not_amendments(container) -> None:
    notice = _notice(container, "LAW-1-1959")
    assert notice.possible_repealing_law_ids == ("LAW-10-2010",)
    assert notice.source_says_not_in_force
    for law_id in ("LAW-3-1961", "LAW-4-1962", "LAW-10-2010"):
        assert _notice(container, law_id) is None


def test_link_counts_only_from_its_own_date(container) -> None:
    before = _notice(container, "LAW-1-1959", date(2009, 12, 31))
    assert before.possible_repealing_law_ids == ()
    assert _notice(container, "LAW-2-1960", date(2010, 12, 31)) is None
    assert _notice(container, "LAW-1-1959", date(1950, 1, 1)) is None


def test_restricted_repealing_law_is_not_named_to_the_public(container) -> None:
    assert _notice(container, "LAW-2-1960").possible_repealing_law_ids == ()
    assert _notice(container, "LAW-2-1960", principal=CENTRAL).possible_repealing_law_ids == (
        "LAW-11-2011",
    )


def test_stored_status_is_unchanged_and_citations_need_review(container) -> None:
    law = container.query_service.get_law_as_of("LAW-1-1959", TODAY)
    assert (law.current_status, law.status_as_of) == (LawStatus.ACTIVE, LawStatus.ACTIVE)

    flagged = container.query_service.verify_citation(CitationRef(law_id="LAW-1-1959"), TODAY)
    assert flagged.status == ImpactStatus.ALIGNED
    assert flagged.needs_legal_review and flagged.repeal_notice is not None

    amended = container.query_service.verify_citation(CitationRef(law_id="LAW-3-1961"), TODAY)
    assert amended.status == ImpactStatus.ALIGNED
    assert amended.needs_legal_review and amended.repeal_notice is None
    assert amended.affecting_law_id == "LAW-10-2010"
    assert "Amendment not confirmed" in amended.detail

    clean = container.query_service.verify_citation(CitationRef(law_id="LAW-10-2010"), TODAY)
    assert not clean.needs_legal_review and clean.repeal_notice is None


def test_rest_catalog_search_and_sdk_carry_the_notice(container) -> None:
    client = TestClient(create_app(container))
    items = {i["law_id"]: i for i in client.get("/v1/laws").json()["items"]}
    assert {k for k, i in items.items() if i["repeal_notice"]} == {"LAW-1-1959", "LAW-2-1960"}

    sdk = HttpNationalLawAdapter(client=client)
    local = container.query_service
    assert sdk.get_law_as_of("LAW-1-1959", TODAY) == local.get_law_as_of("LAW-1-1959", TODAY)
    ref = CitationRef(law_id="LAW-1-1959")
    assert sdk.verify_citation(ref, TODAY) == local.verify_citation(ref, TODAY)
    hits = sdk.search_laws(LawSearchFilter(query="Law 1/1959", as_of_date=TODAY))
    assert next(h for h in hits if h.law_id == "LAW-1-1959").repeal_notice is not None
