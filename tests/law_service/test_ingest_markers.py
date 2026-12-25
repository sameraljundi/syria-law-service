"""Tests for the markers that tell a consumer to check a text before citing it."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from law_service.domain.models import InstrumentType
from law_service.ingest.article_ordinals import ordinal_heading_candidates
from law_service.ingest.articles import split_articles
from law_service.ingest.broken_letters import (
    BROKEN_LETTERS_MARKER,
    broken_letter_keywords,
    is_broken_line,
    mark_broken_letters,
)
from law_service.ingest.clean import clean_extracted_text
from law_service.ingest.marsoum_archive import (
    ArchiveRecord,
    check_scan_text,
    correct_title,
    read_archive_record,
)
from law_service.ingest.pipeline import PreparedLaw, prepare_source
from law_service.ingest.quoted_articles import find_quoted_articles, quoted_article_keywords
from law_service.ingest.relations import extract_relation_candidates
from law_service.ingest.shared_text import mark_shared_texts


def _numbers(body: str) -> list[str]:
    return [number for number, _text in split_articles(body).articles]


# --- quoted articles ----------------------------------------------------------

_AMENDING_LAW = """رئيس الجمهورية
بناء على أحكام الدستور
يصدر ما يلي:
المادة 1
تعدل المادة 11 من قانون العمل رقم 91 لعام 1959 وتصبح على النحو التالي:
المادة 11
يحق لصاحب العمل أن يستخدم العمال بأجر يومي.
المادة 2
ينشر هذا القانون في الجريدة الرسمية.
"""


def test_article_of_another_law_is_marked_as_quoted() -> None:
    assert _numbers(_AMENDING_LAW) == ["1", "11", "2"]
    assert find_quoted_articles(_AMENDING_LAW) == ("11",)
    assert quoted_article_keywords(_AMENDING_LAW) == ("quoted_articles", "quoted_article:11")


def test_law_with_its_own_articles_only_gets_no_marker() -> None:
    body = "\n".join(f"المادة {n}\nيلتزم المكلف بتقديم البيان رقم {n} إلى الدائرة." for n in range(1, 9))
    assert _numbers(body) == [str(n) for n in range(1, 9)]
    assert quoted_article_keywords(body) == ()


def test_a_missing_heading_is_not_taken_for_a_quoted_article() -> None:
    body = "\n".join(f"المادة {n}\nيلتزم المكلف بتقديم البيان السنوي." for n in (1, 2, 4, 5))
    assert find_quoted_articles(body) == ()


def test_a_cited_article_does_not_become_an_article_of_the_law() -> None:
    body = """المادة 1
تلغى
المادة 82 من قانون الموازنة ويستعاض عنها بأحكام هذا القانون.
المادة 2
ينشر هذا القانون في الجريدة الرسمية.
"""
    assert _numbers(body) == ["1", "2"]


# --- article numbers written as words -----------------------------------------


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("المادة الأولى", 1),
        ("المادة الثانية:", 2),
        ("المادة العاشرة", 10),
        ("المادة الحادية عشرة", 11),
        ("المادة الخامسة عشر -", 15),
        ("المادة العشرون", 20),
        ("المادة الثالثة والعشرون", 23),
        ("المادة الحادية والثلاثين", 31),
        ("المادة الأولى بعد المائة", 101),
        ("المادة الخامسة والعشرون بعد المئة", 125),
    ],
)
def test_number_word_is_read(words: str, number: int) -> None:
    assert [value for _match, value in ordinal_heading_candidates(words)] == [number]


def test_law_with_number_words_is_split() -> None:
    body = """المادة الأولى
يسمح باستيراد الآلات الزراعية وفق أحكام المادة الثانية من هذا القانون.
المادة الثانية
تعفى الآلات من الرسوم الجمركية.
المادة الثالثة
ينشر هذا القانون في الجريدة الرسمية.
"""
    result = split_articles(body)
    assert [number for number, _text in result.articles] == ["1", "2", "3"]
    assert not result.unsplit


def test_a_cited_article_in_words_does_not_split_a_law() -> None:
    body = "تعدل الفقرة التالية من\nالمادة الثالثة من المرسوم التشريعي رقم 33 لعام 2005 وتصبح نافذة."
    assert split_articles(body).unsplit


def test_bold_signs_of_the_scan_reader_do_not_hide_headings() -> None:
    raw = "Title: المرسوم 102 لعام 2025\n==============================\n**المادة (1):**\nيعدل الأجر.\n**المادة (2):**\nينشر هذا المرسوم.\n"
    body = clean_extracted_text(raw, source_kind="marsoum").body
    assert "*" not in body
    assert _numbers(body) == ["1", "2"]


# --- decrees read from scans ----------------------------------------------------


def test_file_name_of_the_archive_corrects_the_title() -> None:
    record = ArchiveRecord(file_names=("المرسوم رقم 104 لعام 2026.pdf",), is_scan=True)
    title = "المرسوم رقم (10) لعام 2023: تعيين محافظاً للاذقية"
    assert correct_title(title, record) == "المرسوم رقم (104) لعام 2026: تعيين محافظاً للاذقية"


@pytest.mark.parametrize("names", [(), ("scan-001.pdf",), ("المرسوم رقم 10 لعام 2023.pdf",)])
def test_title_stays_when_the_archive_does_not_contradict_it(names: tuple[str, ...]) -> None:
    title = "المرسوم رقم (10) لعام 2023: تعيين محافظاً للاذقية"
    assert correct_title(title, ArchiveRecord(file_names=names)) == title


_DECREE = """المرسوم رقم /{number}/ لعام {year}
رئيس الجمهورية
بناء على أحكام المرسوم رقم 9 لعام 2022
يرسم ما يلي:
المادة 1
يعين السيد مديرا عاما.
دمشق في {signed}
رئيس الجمهورية
{signed}
"""


@pytest.mark.parametrize(
    ("number", "year", "signed", "doubtful", "wrong_year"),
    [
        ("188", "2026", "11/10/2026", False, False),
        ("188", "2026", "11/10/2016", True, True),
        ("188", "2020", "11/10/2026", True, True),
        ("92", "2026", "11/10/2026", True, False),
    ],
)
def test_scan_text_is_compared_with_the_title(
    number: str, year: str, signed: str, doubtful: bool, wrong_year: bool
) -> None:
    body = _DECREE.format(number=number, year=year, signed=signed)
    check = check_scan_text(body, number="188", year=2026, archive_year=2026)
    assert (check.doubtful, check.wrong_year) == (doubtful, wrong_year)


def _write_marsoum(folder: Path, *, title: str, file_name: str, body: str) -> Path:
    (folder / "results.json").write_text(
        json.dumps([{"id": "77", "files": [{"fileName": file_name, "contentType": "image/jpeg"}]}]),
        encoding="utf-8",
    )
    texts = folder / "texts"
    texts.mkdir()
    path = texts / f"{title.replace('/', ' ')}.txt"
    rule = "=" * 30
    path.write_text(f"Title: {title}\nDate: 2026-05-09\nid: 77\n{rule}\n{body}", encoding="utf-8")
    return path


def test_decree_with_a_misread_title_gets_the_number_of_the_archive(tmp_path: Path) -> None:
    body = _DECREE.format(number="10", year="2023", signed="9/5/2026")
    path = _write_marsoum(
        tmp_path,
        title="المرسوم رقم (10) لعام 2023 تعيين مدير عام",
        file_name="المرسوم رقم 104 لعام 2026.jpg",
        body=body,
    )
    assert read_archive_record(path, "77").is_scan
    law, skip = prepare_source(path, source_tag="syrian_memory_marsoum")
    assert skip is None and law is not None
    assert law.law_id == "PRES-DEC-104-2026"
    assert "104" in law.title_ar and "2023" not in law.title_ar
    assert law.effective_from == date(2026, 5, 9)
    assert {"text_from_scan", "scan_text_doubtful", "id_corrected_from:PRES-DEC-10-2023"} <= set(law.keywords)


def test_date_in_a_text_with_a_misread_year_is_not_used(tmp_path: Path) -> None:
    body = _DECREE.format(number="135", year="2026", signed="25/5/2023").replace(
        "يعين السيد مديرا عاما.", "يعمل بهذا المرسوم اعتبارا من تاريخ 1/6/2023."
    )
    path = _write_marsoum(
        tmp_path, title="المرسوم رقم 135 لعام 2026 تعيين", file_name="135.jpg", body=body
    )
    law, _skip = prepare_source(path, source_tag="syrian_memory_marsoum")
    assert law is not None
    assert law.effective_from == date(2026, 5, 9)
    assert "start_date:in_force" not in law.keywords
    assert "scan_text_doubtful" in law.keywords


# --- one text stored under two laws ---------------------------------------------


def _law(law_id: str, title: str, body: str) -> PreparedLaw:
    return PreparedLaw(
        law_id=law_id,
        law_number=title,
        title_ar=title,
        year=2016,
        instrument_type=InstrumentType.LEGISLATIVE_DECREE,
        issuing_authority="رئيس الجمهورية",
        effective_from=date(2016, 8, 28),
        effective_to=None,
        date_precision="day",
        articles=(("1", body),),
        body=body,
        unsplit=False,
        source_path=f"{law_id}.pdf",
        source_tag="syrian_law_1920_2024",
        keywords=("source:test", "start_date:in_force"),
        aliases=(),
        page_active=True,
    )


_MISSIONS = "تسوى أوضاع الموفدين الذين وضعوا أنفسهم خارج الخدمة وارتكبوا مخالفات. " * 5


def test_text_of_another_law_is_not_kept_under_the_wrong_title() -> None:
    wrong = _law("LEG-DECREE-21-2016", "المرسوم التشريعي 21 لعام 2016 تحديد الرسوم القنصلية", _MISSIONS)
    right = _law("LEG-DECREE-27-2016", "المرسوم التشريعي 27 لعام 2016 تسوية أوضاع الموفدين", _MISSIONS)
    marked_wrong, marked_right = mark_shared_texts([wrong, right])
    assert marked_right == right
    assert marked_wrong.articles == (("unsplit", wrong.title_ar),)
    assert "missing_body" in marked_wrong.keywords
    assert "wrong_source_text:LEG-DECREE-27-2016" in marked_wrong.keywords
    assert "start_date:in_force" not in marked_wrong.keywords


def test_one_law_stored_twice_keeps_both_texts_and_names_the_other() -> None:
    title = "تسوية أوضاع الموفدين"
    first = _law("LEG-DECREE-2-2022", f"المرسوم التشريعي 2 لعام 2022 {title}", _MISSIONS)
    second = _law("PRES-DEC-2-2022", f"المرسوم 2 لعام 2022 {title}", _MISSIONS)
    marked = mark_shared_texts([first, second])
    assert [law.body for law in marked] == [_MISSIONS, _MISSIONS]
    assert "same_text_as:PRES-DEC-2-2022" in marked[0].keywords
    assert "same_text_as:LEG-DECREE-2-2022" in marked[1].keywords


def test_short_texts_are_not_compared() -> None:
    laws = [_law(f"LAW-{n}-2016", f"القانون {n}", "ينشر هذا القانون.") for n in (1, 2)]
    assert mark_shared_texts(laws) == laws


# --- lines whose letters are lost -------------------------------------------------


@pytest.mark.parametrize(
    ("line", "broken"),
    [
        ("ثة تفت ش ة الت ق ق ا ل", True),
        ("بالحبس من شهر إلى سنة وبالغرامة مائة ليرة.", False),
        ("دمشق في 21/7/1425 هـ الموافق لـ 6/9/2004 م", False),
        ("لا ا ا", False),
        ("من كل رسم أو طابع .", False),
        ("أو نص في هذا القانون.", False),
    ],
)
def test_broken_line_is_recognised(line: str, broken: bool) -> None:
    assert is_broken_line(line) is broken


def test_marker_names_the_article_and_leaves_the_text_alone() -> None:
    articles = (("1", "نص سليم لا عيب فيه."), ("2", "نص سليم.\nثة تفت ش ة الت ق ق ا ل"))
    assert broken_letter_keywords(articles) == (BROKEN_LETTERS_MARKER, "broken_letters_article:2")
    law = replace(_law("LAW-1-2016", "القانون 1", "نص"), articles=articles)
    (marked,) = mark_broken_letters([law])
    assert marked.articles == articles
    assert BROKEN_LETTERS_MARKER in marked.keywords


# --- citations that look like headings ---------------------------------------------


def test_filling_a_gap_does_not_bring_back_a_cited_article() -> None:
    body = "المادة 1\nأ.\nالمادة 2\nتلغى\nالمادة 4 ويستعاض عنها بما يأتي.\nالمادة 5\nب."
    assert _numbers(body) == ["1", "2", "5"]


@pytest.mark.parametrize(
    "citation",
    ["تطبق أحكام هذه\nالمادة 40 على الجميع.", "يعمل بالنص الجديد\nالمادة 40 المعدلة بالقانون السابق."],
)
def test_words_beside_a_number_show_a_citation(citation: str) -> None:
    assert _numbers(f"المادة 1\n{citation}\nالمادة 2\nينشر هذا القانون.") == ["1", "2"]


def test_an_article_named_in_the_preamble_is_not_the_first_article() -> None:
    body = "بناء على الدستور\nالمادة 111 وما بعدها\nيرسم ما يلي:\nالمادة 1\nيعين.\nالمادة 2\nينشر."
    assert _numbers(body) == ["1", "2"]


@pytest.mark.parametrize(
    "citation",
    ["يعدل النص وفق أحكام\nالمادة الثانية المذكورة.", "يعدل النص\nالمادة الثانية من القانون رقم 5 لعام 2000."],
)
def test_cited_articles_in_words_are_skipped_between_real_ones(citation: str) -> None:
    body = f"المادة الأولى\n{citation}\nالمادة الثانية\nينشر هذا القانون."
    articles = dict(split_articles(body).articles)
    assert articles["2"] == "ينشر هذا القانون."


def test_number_of_an_amended_decree_does_not_replace_the_own_number() -> None:
    title = "المرسوم رقم 104 لعام 2026 تعديل المرسوم رقم 9 لعام 2022"
    record = ArchiveRecord(file_names=("المرسوم رقم 9 لعام 2022.pdf",), is_scan=True)
    assert correct_title(title, record) == title


def test_a_title_without_a_subject_does_not_take_the_text() -> None:
    laws = [
        _law("PRES-DEC-1-2016", "المرسوم 1 لعام 2016", _MISSIONS),
        _law("LAW-2-2016", "القانون 2 لعام 2016 إحداث هيئة الطيران المدني", _MISSIONS),
    ]
    assert [law.body for law in mark_shared_texts(laws)] == [_MISSIONS, _MISSIONS]


def test_a_dropped_text_leaves_no_date_or_marker_behind() -> None:
    wrong = replace(
        _law("LEG-DECREE-21-2016", "المرسوم التشريعي 21 لعام 2016 تحديد الرسوم القنصلية", _MISSIONS),
        effective_from=date(2011, 1, 1),
        keywords=("issue_date:2016-08-28", "start_date:in_force", "quoted_articles", "quoted_article:3"),
    )
    right = _law("LEG-DECREE-27-2016", "المرسوم التشريعي 27 لعام 2016 تسوية أوضاع الموفدين", _MISSIONS)
    marked, _owner = mark_shared_texts([wrong, right])
    assert marked.effective_from == date(2016, 8, 28)
    assert not [word for word in marked.keywords if word.startswith(("quoted", "start_date"))]


def test_change_verb_with_a_split_letter_is_an_amendment() -> None:
    scan = extract_relation_candidates(
        source_law_id="LAW-8-2016",
        title_ar="القانون 8 لعام 2016",
        body="المادة 1\nت عدل المادة 6 من القانون رقم 5 لعام 2014 لتصبح على النحو الآتي.",
        known_ids={"LAW-8-2016", "LAW-5-2014"},
        names=None,
    )
    found = {c.target_law_id: (c.relation_type.value, c.target_articles) for c in scan.candidates}
    assert found == {"LAW-5-2014": ("amends", ("6",))}
