"""Tests for the first and last day of a law, and for later laws that extend it."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from typing import Optional

import pytest

from law_service.ingest.application_period import parse_end_of_application, parse_in_force_date
from law_service.ingest.articles import split_articles
from law_service.ingest.clean import clean_extracted_text
from law_service.ingest.extensions import apply_extensions

ISSUED = date(2010, 3, 10)
PUBLISHED = date(2010, 3, 20)


def _start(clause: str) -> Optional[date]:
    body = f"المادة 1\nنص المادة.\nالمادة 2\nينشر هذا القانون في الجريدة الرسمية {clause}"
    return parse_in_force_date(
        body, issue_date=ISSUED, publication_date=PUBLISHED, year_hint=ISSUED.year
    )


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("ويعمل به بعد ثلاثين يوماً من تاريخ نشره.", date(2010, 4, 19)),
        ("ويعمل به بعد /30/ يوماً من تاريخ صدوره.", date(2010, 4, 9)),
        ("ويعمل به بعد ستة أشهر من تاريخ نشره.", date(2010, 9, 20)),
        ("ويعد نافذاً من اليوم الذي يلي تاريخ نشره.", date(2010, 3, 21)),
        ("ويعمل به من بداية الشهر الذي يلي تاريخ صدوره.", date(2010, 4, 1)),
        ("ويعمل به من تاريخ صدوره.", ISSUED),
        ("ويعمل به من . 2010-06-01", date(2010, 6, 1)),
    ],
)
def test_start_date_stated_in_the_text(clause: str, expected: date) -> None:
    assert _start(clause) == expected


def test_law_without_a_stated_start_gets_no_date() -> None:
    assert _start("") is None


def test_end_is_the_first_day_after_the_law_ends() -> None:
    body = "المادة 1\nنص.\nالمادة 2\nينشر هذا القانون ويعمل به لغاية 31 كانون الأول 2011."
    assert parse_end_of_application(body, start=ISSUED) == date(2012, 1, 1)


def test_end_after_a_period_from_publication() -> None:
    body = "المادة 1\nنص.\nالمادة 2\nينشر هذا القانون ويعمل به لمدة ستة أشهر من تاريخ نشره."
    end = parse_end_of_application(
        body, start=PUBLISHED, issue_date=ISSUED, publication_date=PUBLISHED
    )
    assert end == date(2010, 9, 20)


@dataclass(frozen=True)
class _Law:
    law_id: str
    body: str
    effective_from: date
    effective_to: Optional[date] = None
    keywords: tuple[str, ...] = ()


ONE_YEAR_LAW = _Law(
    "LEG-DECREE-28-2013", "المادة 1\nنص.", date(2013, 5, 13), date(2014, 5, 13)
)


def _extending(law_id: str, start: date, text: str) -> _Law:
    return _Law(law_id, f"المادة 1\n{text}\nالمادة 2\nينشر هذا المرسوم في الجريدة الرسمية.", start)


def _ends(*laws: _Law) -> dict[str, Optional[date]]:
    return {law.law_id: law.effective_to for law in apply_extensions(laws)}


def test_each_extension_moves_the_end_of_the_law_it_names() -> None:
    second = _extending(
        "LEG-DECREE-17-2014",
        date(2014, 5, 1),
        "يمدد العمل بالمرسوم التشريعي رقم 28 تاريخ 2013-5-13 سنة ثانية.",
    )
    third = _extending(
        "LEG-DECREE-24-2015",
        date(2015, 5, 1),
        "يمدد العمل بالمرسوم التشريعي رقم 28 تاريخ 2013-5-13 لسنة ثالثة.",
    )
    ends = _ends(third, ONE_YEAR_LAW, second)
    assert ends["LEG-DECREE-28-2013"] == date(2016, 5, 13)
    assert ends["LEG-DECREE-17-2014"] == date(2015, 5, 13)


def test_extension_never_moves_an_end_back() -> None:
    late = _extending(
        "LAW-9-2014",
        date(2014, 1, 1),
        "يمدد العمل بالمرسوم التشريعي رقم 28 لعام 2013 لغاية 1-1-2014.",
    )
    assert _ends(ONE_YEAR_LAW, late)["LEG-DECREE-28-2013"] == date(2014, 5, 13)


def test_extension_of_an_unknown_law_changes_nothing() -> None:
    other = _extending(
        "LAW-9-2014", date(2014, 1, 1), "يمدد العمل بالقانون رقم 77 لعام 2012 سنة ثانية."
    )
    assert _ends(ONE_YEAR_LAW, other) == {"LEG-DECREE-28-2013": date(2014, 5, 13), "LAW-9-2014": None}


def _numbers(body: str) -> list[str]:
    return [number for number, _ in split_articles(body).articles]


def test_heading_after_a_title_that_ends_in_min_letters_is_kept() -> None:
    body = "المادة 1\nنص.\nالمادة 2\nنص.\nفي التضامن\nالمادة 3\nنص.\nالمادة 4\nنص."
    assert _numbers(body) == ["1", "2", "3", "4"]


def test_heading_after_a_stray_heading_word_is_kept() -> None:
    body = "المادة 1\nنص.\nالمادة\nالمادة 2\nتسري الأحكام.\nالمادة 3\nنص."
    assert _numbers(body) == ["1", "2", "3"]


def test_citation_at_the_start_of_a_line_is_not_an_article() -> None:
    body = "المادة 1\nنص وفق أحكام\nالمادة 9 من هذا القانون.\nالمادة 2\nنص."
    assert _numbers(body) == ["1", "2"]


def test_last_words_of_a_law_without_a_signature_stay() -> None:
    raw = "رئيس الجمهورية\nيرسم ما يلي:\nالمادة 1\nتطبق المحاكم الشرعية هذا النص.\nالنهائية"
    assert clean_extracted_text(raw).body.endswith("النهائية")


def test_deadline_of_another_verb_does_not_end_the_law() -> None:
    body = (
        "المادة 1\nنص.\nالمادة 2\nينشر هذا القانون ويعمل به من تاريخ صدوره "
        "ويعفى المكلفون من الغرامات إذا سددوا حتى 31/12/2011"
    )
    assert parse_end_of_application(body, start=ISSUED) is None


def test_law_that_also_changes_something_else_does_not_end_with_the_extension() -> None:
    mixed = _Law(
        "LAW-9-2014",
        "المادة 1\nيحدد معدل الضريبة بخمسة بالمئة.\nالمادة 2\n"
        "يمدد العمل بالمرسوم التشريعي رقم 28 لعام 2013 سنة ثانية.\n"
        "المادة 3\nينشر هذا القانون في الجريدة الرسمية.",
        date(2014, 5, 1),
    )
    ends = _ends(ONE_YEAR_LAW, mixed)
    assert ends == {"LEG-DECREE-28-2013": date(2015, 5, 13), "LAW-9-2014": None}


def test_signature_check_is_fast_on_a_long_dotted_line() -> None:
    raw = "رئيس الجمهورية\nيرسم ما يلي:\nالمادة 1\nنص المادة.\nدمشق " + "." * 5000 + " x"
    started = time.perf_counter()
    clean_extracted_text(raw)
    assert time.perf_counter() - started < 1
