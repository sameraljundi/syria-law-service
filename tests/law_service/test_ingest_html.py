"""Tests for reading law text from the saved parliament HTML pages."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from law_service.ingest.articles import split_articles
from law_service.ingest.broken_letters import mark_broken_letters
from law_service.ingest.corpus_spelling import repair_corpus_spelling
from law_service.ingest.html_source import (
    HTML_TEXT_MARKER,
    HtmlPages,
    extract_html_text,
    html_scan_url,
    html_to_text,
)
from law_service.ingest.pipeline import _html_text, _prefer_collision, prepare_source

_NAME = "123_القانون 5 لعام 2001 قانون التجربة"
_LAW = (
    "<p>رئيس الجمهورية</p><p>بناء على أحكام الدستور</p><p>يصدر ما يلي:</p>"
    "<p>المادة 1</p><p>يحدث في وزارة المالية صندوق خاص يسمى صندوق التجربة ويتمتع بالشخصية الاعتبارية.</p>"
    "<p>المادة 2</p><p>ينشر هذا القانون في الجريدة الرسمية.</p>"
)


@dataclass(frozen=True)
class _Stored:
    source_path: str
    body: str
    keywords: tuple[str, ...] = ()
    law_id: str = "LEG-DECREE-22-2016"
    year: int = 2016


def _page(body: str, status: str = "نافذ") -> str:
    return (
        '<!DOCTYPE html><html><head><title>عنوان</title>'
        '<meta http-equiv="Content-Type" content="text/html; charset=windows-1256"></head><body>'
        "<div>القانون 5 لعام 2001 قانون التجربة</div><blockquote>قانون رقم /5/ للعام 2001<br>"
        "التاريخ-ميلادي: <span>2001-03-04</span><br>نشر بتاريخ: <span>2001-03-04</span></blockquote>"
        f"<strong>معلومات عن هذا القانون:</strong><br><div> {status}</div><script>var a='<p>x</p>';</script>"
        f"<div>{body}</div><div>عدد المشاهدات: 10</div><div>التعليقات:</div></body></html>"
    )


def _sources(tmp_path: Path, html: bytes | None) -> tuple[Path, HtmlPages]:
    pdf = tmp_path / "pdf" / "2001" / f"{_NAME}.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"%PDF-1.4 not readable")
    page = tmp_path / "html" / "2001" / f"{_NAME}.html"
    page.parent.mkdir(parents=True)
    if html is not None:
        page.write_bytes(html)
    return pdf, HtmlPages.read(tmp_path / "html")


def test_page_is_read_as_utf8_although_it_declares_windows_1256(tmp_path: Path) -> None:
    path = tmp_path / "a.html"
    path.write_bytes(_page(_LAW).encode("utf-8"))
    assert "صندوق التجربة" in extract_html_text(path)


def test_page_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "a.html"
    path.write_bytes(_page(_LAW).encode("cp1256"))
    with pytest.raises(UnicodeDecodeError):
        extract_html_text(path)


def test_list_numbers_that_the_browser_draws_are_written() -> None:
    html = '<ol><li value="NaN">الأول</li><li value="">الثاني</li><li value="5"><p>الخامس</p></li><li>السادس</li></ol>'
    assert html_to_text(html).split("\n") == ["1. الأول", "2. الثاني", "5. الخامس", "6. السادس"]


def test_list_start_type_and_nesting() -> None:
    html = '<ol start="3"><li>أ<ul><li>ب</li></ul></li><li>ج</li></ol><ol style="list-style: none"><li>د</li></ol>'
    assert html_to_text(html).split("\n") == ["3. أ", "• ب", "4. ج", "د"]


def test_table_row_stays_on_one_line_and_long_cells_keep_their_lines() -> None:
    row = "<table><tr><td><p>المرتبة</p></td><td><p>الراتب</p></td></tr><tr><td>1</td><td>500</td></tr></table>"
    assert html_to_text(row).split("\n") == ["المرتبة\tالراتب", "1\t500"]
    layout = "<table><tr><td><p>المادة 1</p><p>نص</p></td><td><p>المادة 2</p><p>نص</p></td></tr></table>"
    assert html_to_text(layout).split("\n") == ["المادة 1", "نص", "المادة 2", "نص"]


def test_inline_tags_do_not_break_a_word_and_hidden_text_is_left_out() -> None:
    assert html_to_text('<p>ال<b>قانو</b>ن<span style="display: none;">خفي</span> نافذ</p>') == "القانون نافذ"


def test_scan_link_is_made_absolute_and_ignores_the_menu() -> None:
    page = '<a href="/laws/menu.pdf">x</a>' + _page('<a href="/laws/Decree/18 2011_1.0.0.tif">اذهب الى الرابط المرفق</a>')
    assert html_scan_url(page) == "http://parliament.gov.sy/laws/Decree/18%202011_1.0.0.tif"
    assert html_scan_url(_page(_LAW)) == ""


def test_law_takes_its_text_from_the_page_and_keeps_the_pdf_as_source(tmp_path: Path) -> None:
    pdf, pages = _sources(tmp_path, _page(_LAW).encode("utf-8"))
    law, skip = prepare_source(pdf, source_tag="syrian_law_1920_2024", html_pages=pages)
    assert skip is None
    assert law.law_id == "LAW-5-2001"
    assert [number for number, _ in law.articles] == ["1", "2"]
    assert "صندوق التجربة" in law.articles[0][1]
    assert law.source_path == str(pdf)
    assert HTML_TEXT_MARKER in law.keywords
    assert any(word.startswith("text_source_sha256:") for word in law.keywords)
    assert f"source_file:{pdf.as_posix()}" in law.keywords


def test_repairs_made_for_pdf_letters_leave_html_text_alone(tmp_path: Path) -> None:
    broken_look = _LAW.replace("يحدث في", "ب ج د ه و ز<br>إال يحدث في")
    pdf, pages = _sources(tmp_path, _page(broken_look).encode("utf-8"))
    law, _ = prepare_source(pdf, source_tag="syrian_law_1920_2024", html_pages=pages)
    assert mark_broken_letters([law]) == [law]
    assert repair_corpus_spelling([law]) == [law]


def test_missing_page_falls_back_to_the_pdf(tmp_path: Path) -> None:
    _, pages = _sources(tmp_path, None)
    assert pages.find(tmp_path / "pdf" / "2001" / f"{_NAME}.pdf") is None


def test_heading_with_shadda_opens_an_article() -> None:
    split = split_articles("المادّة 1: نص أول.\nالمادّة 2- 1: نص ثان.\n2: فقرة.\nالمادّة 3: نص ثالث.")
    assert [number for number, _ in split.articles] == ["1", "2", "3"]


def test_doubled_heading_word_is_not_left_in_the_article_above() -> None:
    split = split_articles(
        "المادة - 208 – نص أول.\nالمادة المادة - 209 – نص ثان.\n"
        "المادة الماد-210 – مع مراعاة أحكام المادة 208 من هذا القانون.\nالمادة المادة - 211 – نص رابع."
    )
    assert [number for number, _ in split.articles] == ["208", "209", "210", "211"]
    assert dict(split.articles)["208"] == "نص أول."
    assert dict(split.articles)["210"].startswith("مع مراعاة")


def test_clause_number_after_bis_is_not_part_of_the_article_number() -> None:
    split = split_articles("المادة 625\nنص أول.\nالمادة 625 مكرر\n1-آ ـ يعاقب بالحبس.\nالمادة 626\nنص.")
    assert [number for number, _ in split.articles] == ["625", "625مكرر", "626"]
    assert dict(split.articles)["625مكرر"].startswith("1-آ")


def test_quoted_heading_behind_a_quote_mark_or_dash_is_a_heading() -> None:
    quoted = split_articles(
        'المادة (1)\nتعدل البنود من المادة (5) من القانون رقم 21 حسب الآتي:\n"المادة (5)\n1. نشر الوعي.\nالمادة (2)\nينشر.'
    )
    assert [number for number, _ in quoted.articles] == ["1", "5", "2"]
    assert dict(quoted.articles)["5"] == "1. نشر الوعي."
    dashed = split_articles("المادة 1\nتعدل المواد حسب الآتي:\n- المادة /5/ -آ- تشكل لجنة.\nالمادة 2\nينشر.")
    assert [number for number, _ in dashed.articles] == ["1", "5", "2"]


def test_heading_between_slashes_right_after_a_colon_is_a_heading() -> None:
    split = split_articles("تعدل المواد من /116 وحتى 127/ وفق الآتي: المادة /116/ أعضاء الهيئة هم:\nالمادة /117/\nيعين.")
    assert [number for number, _ in split.articles] == ["116", "117"]


def test_page_that_only_links_a_file_has_no_body(tmp_path: Path) -> None:
    link = '<p>الملاك الخاص بالمديرية العامة</p><p>الرجاء الضغط على الرابط التالي:</p><a href="/laws/a.pdf">a.pdf</a>'
    _, pages = _sources(tmp_path, _page(link).encode("utf-8"))
    assert _html_text(next(iter(pages.by_key.values()))) == ""


def test_same_law_saved_twice_keeps_the_page_whose_date_is_the_signing_date() -> None:
    text = "نص " * 200 + "دمشق في 29 / 11 / 1437 هجري الموافق لـ 1 / 9 / 2016 ميلادي"
    wrong = _Stored("x/17271_المرسوم التشريعي رقم _22_ لعام 2016.pdf", text, ("issue_date:2016-11-23",))
    right = _Stored("x/17330_المرسوم التشريعي رقم _22_ لعام 2016.pdf", text, ("issue_date:2016-09-01",))
    assert _prefer_collision(wrong, right) is right
    assert _prefer_collision(right, wrong) is right
    longer = _Stored(wrong.source_path, "نص " * 400)
    assert _prefer_collision(right, longer) is longer
