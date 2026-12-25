"""A number that several laws share never silently finds the wrong law."""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from law_service.application import EnactLawCommand
from law_service.application.dtos import DraftArticleInput
from law_service.domain import (
    AmbiguousLawNameError,
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawSearchFilter,
)
from law_service.infrastructure.persistence.mappers import build_aliases_for_law
from law_service.infrastructure.retrieval import extract_article_number, parse_citations
from law_service.interfaces.http import build_sqlite_container, create_app
from law_service.interfaces.mcp import McpLawServer
from law_service.sdk.http_adapter import HttpNationalLawAdapter

CENTRAL = ConsumerPrincipal(
    consumer_id="central-gazette",
    tier=ConsumerTier.CENTRAL_AUTHORITY,
    clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
)
LAW = InstrumentType.PARLIAMENTARY_LAW
LEGISLATIVE = InstrumentType.LEGISLATIVE_DECREE
PRESIDENTIAL = InstrumentType.PRESIDENTIAL_DECREE
CABINET = InstrumentType.CABINET_RESOLUTION
REGULATION = InstrumentType.NATIONAL_REGULATION

# (ID, printed number, kind). The presidential decrees are saved last, as an import does.
CORPUS = (
    ("LAW-48-1972", "Law 48/1972", LAW),
    ("LEG-DECREE-48-1972", "Legislative Decree 48/1972", LEGISLATIVE),
    ("LEG-DECREE-13-2006", "Legislative Decree 13/2006", LEGISLATIVE),
    ("LAW-18-2021", "Law 18/2021", LAW),
    ("LEG-DECREE-84-1949", "Legislative Decree 84/1949", LEGISLATIVE),
    ("LAW-8-2007", "Law 8/2007", LAW),
    ("LEG-DECREE-8-2007", "Legislative Decree 8/2007", LEGISLATIVE),
    ("REG-5-2015", "Decision 5/2015", REGULATION),
    ("CAB-RES-7-2016", "Cabinet Resolution 7/2016", CABINET),
    ("PRES-DEC-13-2006", "Presidential Decree 13/2006", PRESIDENTIAL),
    ("PRES-DEC-98-1961", "Presidential Decree 98/1961", PRESIDENTIAL),
)


def _enact(container, law_id: str, number: str, kind: InstrumentType, **extra) -> None:
    year = int(number[-4:])
    fields = {"title_ar": f"نص تجريبي {law_id}", **extra}
    container.command_service.enact_law(
        EnactLawCommand(
            law_id=law_id,
            law_number=number,
            year=year,
            instrument_type=kind,
            issuing_authority="Test authority",
            effective_from=date(year, 1, 1),
            articles=(DraftArticleInput(article_number="1", text_ar="مادة تجريبية"),),
            **fields,
        ),
        CENTRAL,
    )


def _container(db_file: Path, corpus=CORPUS):
    built = build_sqlite_container(db_file)
    for law_id, number, kind in corpus:
        _enact(built, law_id, number, kind)
    return built


@pytest.fixture(params=["saved in order", "saved in reverse"])
def container(request, tmp_path: Path):
    corpus = CORPUS if request.param == "saved in order" else CORPUS[::-1]
    return _container(tmp_path / "laws.sqlite", corpus)


def _found(container, name: str):
    view = container.query_service.get_law_as_of(name)
    return view.law_id if view else None


def _exact_hits(container, query: str) -> set[str]:
    hits = container.query_service.search_laws(LawSearchFilter(query=query, limit=20))
    return {hit.law_id for hit in hits if "exact" in hit.match_sources}


@pytest.mark.parametrize(
    ("name", "law_id"),
    [
        ("المرسوم التشريعي رقم 13 لعام 2006", "LEG-DECREE-13-2006"),
        ("المرسوم التشريعي رقم ١٣ لعام ٢٠٠٦", "LEG-DECREE-13-2006"),
        ("مرسوم تشريعي 13/2006", "LEG-DECREE-13-2006"),
        ("Legislative Decree 13/2006", "LEG-DECREE-13-2006"),
        ("المرسوم الرئاسي رقم 13 لعام 2006", "PRES-DEC-13-2006"),
        ("Presidential Decree 13/2006", "PRES-DEC-13-2006"),
        ("القانون رقم 48 لعام 1972", "LAW-48-1972"),
        ("القانون رقم 48 لسنة 1972", "LAW-48-1972"),
        ("Law 48 of 1972", "LAW-48-1972"),
        ("المرسوم رقم 48 لعام 1972", "LEG-DECREE-48-1972"),
        ("Decree 98/1961", "PRES-DEC-98-1961"),
        ("القرار رقم 5 لعام 2015", "REG-5-2015"),
        ("Decision 5/2015", "REG-5-2015"),
        ("قرار مجلس الوزراء رقم 7 لعام 2016", "CAB-RES-7-2016"),
        ("18/2021", "LAW-18-2021"),
        ("LEG-DECREE-48-1972", "LEG-DECREE-48-1972"),
    ],
)
def test_a_name_finds_the_law_of_its_own_kind(container, name: str, law_id: str) -> None:
    assert _found(container, name) == law_id
    assert _exact_hits(container, name) == {law_id}


@pytest.mark.parametrize(
    "name",
    ["المرسوم التشريعي رقم 98 لعام 1961", "Law 98/1961", "القانون رقم 5 لعام 2015"],
)
def test_a_name_never_finds_a_law_of_another_kind(container, name: str) -> None:
    assert _found(container, name) is None
    assert _exact_hits(container, name) == set()


def test_search_finds_a_legislative_decree_that_is_called_a_law(container) -> None:
    # The Civil Code is a legislative decree, but everyone cites it as a law
    assert _exact_hits(container, "القانون المدني رقم 84 لعام 1949") == {"LEG-DECREE-84-1949"}
    assert _exact_hits(container, "ما نص قانون 84/1949") == {"LEG-DECREE-84-1949"}
    # The words of the name do not say which of the two is meant, so both are shown
    both = {"LAW-8-2007", "LEG-DECREE-8-2007"}
    assert _exact_hits(container, "قانون الاستثمار رقم 8 لعام 2007") == both
    assert _exact_hits(container, "Law 8/2007") == {"LAW-8-2007"}


def test_a_direct_lookup_does_not_swap_a_law_for_a_decree(container) -> None:
    assert _found(container, "القانون رقم 84 لعام 1949") is None
    with pytest.raises(AmbiguousLawNameError, match="LAW-8-2007, LEG-DECREE-8-2007"):
        container.query_service.get_law_as_of("Investment Law 8/2007")


@pytest.mark.parametrize(
    ("name", "law_ids"),
    [
        ("48/1972", ("LAW-48-1972", "LEG-DECREE-48-1972")),
        ("٤٨ / ١٩٧٢", ("LAW-48-1972", "LEG-DECREE-48-1972")),
        ("مرسوم 13/2006", ("LEG-DECREE-13-2006", "PRES-DEC-13-2006")),
        ("المرسوم رقم 13 لعام 2006", ("LEG-DECREE-13-2006", "PRES-DEC-13-2006")),
    ],
)
def test_a_shared_name_reports_every_law_instead_of_choosing(container, name: str, law_ids) -> None:
    service = container.query_service
    for lookup in (
        service.get_law_as_of,
        service.get_law_history,
        lambda n: service.get_article_as_of(n, "1"),
    ):
        with pytest.raises(AmbiguousLawNameError) as caught:
            lookup(name)
        assert all(law_id in str(caught.value) for law_id in law_ids)
    assert _exact_hits(container, name) == set(law_ids)


def test_search_reads_the_kind_named_next_to_the_number(container) -> None:
    assert _exact_hits(container, "ما نص القانون رقم 48 لسنة 1972 المادة 1؟") == {"LAW-48-1972"}
    assert _exact_hits(container, "قانون تصديق المرسوم 48/1972") == {"LEG-DECREE-48-1972"}
    assert _exact_hits(container, "تعديل للمرسوم التشريعي رقم 13 لعام 2006") == {"LEG-DECREE-13-2006"}
    assert _exact_hits(container, "عملا بالقانون رقم 18 لعام 2021") == {"LAW-18-2021"}


def test_a_kind_inside_another_word_is_not_a_kind() -> None:
    (cited,) = parse_citations("قانون الاستقرار رقم 18 لعام 2021")
    assert "LAW-18-2021" in cited.law_id_candidates
    assert parse_citations("إقرار رقم 18 لعام 2021") == []
    assert parse_citations("bylaw 18/2021") == []


def test_a_long_run_of_spaces_does_not_stall_the_search() -> None:
    started = time.perf_counter()
    assert parse_citations("law" + " " * 50_000 + "x") == []
    assert extract_article_number("article" + " " * 50_000 + "x") is None
    assert time.perf_counter() - started < 1


def test_titles_and_registered_names_still_work(tmp_path: Path) -> None:
    built = _container(tmp_path / "laws.sqlite")
    _enact(
        built,
        "LEG-DECREE-50-2020",
        "Legislative Decree 50/2020",
        LEGISLATIVE,
        title_ar="قانون الموازنة رقم 50 لعام 2020",
        aliases=("Budget Decree", "LEG-DECREE-5-2020"),
    )
    assert _found(built, "قانون الموازنة رقم 50 لعام 2020") == "LEG-DECREE-50-2020"
    assert _found(built, "Budget Decree") == "LEG-DECREE-50-2020"
    assert _exact_hits(built, "what does LEG-DECREE-5-2020 say") == {"LEG-DECREE-50-2020"}


def test_an_id_outside_the_usual_pattern_is_found_by_its_number(tmp_path: Path) -> None:
    built = build_sqlite_container(tmp_path / "laws.sqlite")
    _enact(built, "DECREE-9-2024", "Legislative Decree 9/2024", LEGISLATIVE)
    assert _found(built, "المرسوم التشريعي رقم 9 لعام 2024") == "DECREE-9-2024"
    assert _found(built, "المرسوم التشريعي رقم 9 لسنة 2024") == "DECREE-9-2024"
    assert _found(built, "9/2024") == "DECREE-9-2024"
    assert _found(built, "Law 9/2024") is None

    _enact(built, "PRES-DEC-9-2024", "Presidential Decree 9/2024", PRESIDENTIAL)
    assert _found(built, "مرسوم تشريعي رقم 9 لعام 2024") == "DECREE-9-2024"
    for shared in ("9/2024", "مرسوم 9/2024"):
        with pytest.raises(AmbiguousLawNameError, match="DECREE-9-2024, PRES-DEC-9-2024"):
            built.query_service.get_law_as_of(shared)


def test_a_law_the_caller_may_not_read_is_not_disclosed(tmp_path: Path) -> None:
    built = build_sqlite_container(tmp_path / "laws.sqlite")
    _enact(built, "LAW-48-1972", "Law 48/1972", LAW)
    _enact(
        built,
        "LEG-DECREE-48-1972",
        "Legislative Decree 48/1972",
        LEGISLATIVE,
        clearance_level=ClearanceLevel.GOV_INTERNAL,
    )
    assert _found(built, "48/1972") == "LAW-48-1972"
    with pytest.raises(AmbiguousLawNameError):
        built.query_service.get_law_as_of("48/1972", principal=CENTRAL)


def test_each_kind_registers_only_its_own_names(container) -> None:
    with container.uow_factory() as uow:
        names = {
            law_id: set(build_aliases_for_law(uow.laws.get_by_id(law_id)))
            for law_id, _, _ in CORPUS
        }
    assert "المرسوم التشريعي رقم 13 لعام 2006" in names["LEG-DECREE-13-2006"]
    assert "المرسوم الرئاسي رقم 13 لعام 2006" in names["PRES-DEC-13-2006"]
    assert not any("تشريعي" in n or "legislative" in n for n in names["PRES-DEC-13-2006"])
    assert "القرار رقم 5 لعام 2015" in names["REG-5-2015"]
    for law_id in ("REG-5-2015", "CAB-RES-7-2016"):
        assert not any("قانون" in n or n.startswith("law ") for n in names[law_id])


def test_the_api_the_client_and_the_ai_tool_all_report_a_shared_name(container) -> None:
    client = TestClient(create_app(container))
    name = "المرسوم رقم 13 لعام 2006"

    response = client.get(f"/v1/laws/{name}")
    assert response.status_code == 409
    assert response.json()["error_type"] == "AmbiguousLawNameError"
    assert "LEG-DECREE-13-2006, PRES-DEC-13-2006" in response.json()["detail"]

    with pytest.raises(AmbiguousLawNameError, match="LEG-DECREE-13-2006, PRES-DEC-13-2006"):
        HttpNationalLawAdapter(client=client).get_law_as_of(name)

    reply = McpLawServer(container.query_service).handle_jsonrpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_law_as_of", "arguments": {"law_id": "13/2006"}},
        }
    )
    assert reply["result"]["isError"] is True
    assert "LEG-DECREE-13-2006, PRES-DEC-13-2006" in reply["result"]["content"][0]["text"]
