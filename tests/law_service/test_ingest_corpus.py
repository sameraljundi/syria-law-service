"""Tests for checks and repairs that look at the text of many laws."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

import pytest

from law_service.ingest.corpus_check import (
    LawSize,
    find_losses,
    find_number_gaps,
    law_size,
    read_law_sizes,
    review_corpus,
    severe_losses,
)
from law_service.ingest.corpus_spelling import CorpusSpelling, repair_corpus_spelling
from law_service.ingest.letters import repair_pdf_pages, repair_with_spelling
from law_service.ingest.pipeline import IngestReport, _replacement_blockers


@dataclass(frozen=True)
class _Law:
    title_ar: str
    body: str
    articles: tuple[tuple[str, str], ...]


def _spelling(*texts: str) -> CorpusSpelling:
    return CorpusSpelling.read(texts)


# --- digits -----------------------------------------------------------------


def test_letter_repair_never_changes_the_digits_of_a_number() -> None:
    order = "المادة 17 يعدل القانون رقم 148 لعام 1949 بمبلغ 250000"
    spell = "المادة 71 يعدل القانون رقم 841 لعام 9491 بمبلغ 000052"
    assert repair_with_spelling(order, spell) == order


def test_letter_repair_keeps_digits_when_the_number_is_elsewhere_on_the_page() -> None:
    order = ["المادة 17\nيتألف المجلس من 91-71 عضوا\nالمادة 18"]
    spell = ["المادة\nيتألف المجلس من 91-71 عضوا\nالمادة 18"]
    assert "المادة 17" in repair_pdf_pages(order, spell)


def test_letter_repair_still_takes_the_spelling_of_words() -> None:
    assert repair_with_spelling("خالل 30 يوما", "خلال 30 يوما") == "خلال 30 يوما"


# --- spelling from the whole corpus -------------------------------------------


@pytest.mark.parametrize(
    ("wrong", "right"),
    [
        ("خالل", "خلال"),
        ("االجتماعية", "الاجتماعية"),
        ("وتعديالته", "وتعديلاته"),
        ("لالستثمار", "للاستثمار"),
        ("اإلفالس", "الإفلاس"),
    ],
)
def test_swapped_word_takes_the_common_spelling(wrong: str, right: str) -> None:
    spelling = _spelling(f"{right} " * 20 + wrong)
    assert spelling.correct(wrong) == right


def test_impossible_start_is_repaired_without_a_known_word() -> None:
    assert _spelling("").correct("األشنيات") == "الأشنيات"


def test_doubled_alef_is_not_treated_as_a_swap() -> None:
    assert _spelling("المدعى " * 10).correct("االمدعى") is None


def test_right_words_stay() -> None:
    spelling = _spelling("المال العام " * 20 + "الا " * 5)
    assert spelling.correct("المال") is None
    assert spelling.correct("إلى") is None


def test_real_word_changes_only_when_its_neighbours_fit() -> None:
    spelling = _spelling("على خلاف ذلك " * 9 + "كل من خالف احكام القانون " * 9)
    assert spelling.correct("خالف", "على", "ذلك") == "خلاف"
    assert spelling.correct("خالف", "من", "احكام") is None


def test_next_heading_is_not_evidence_for_the_word_before_it() -> None:
    spelling = _spelling("ثلاثة المادة " * 9 + "لسنة ثالثة المادة")
    assert spelling.correct("ثالثة", "لسنة", "المادة") is None


def test_student_and_students_are_never_exchanged() -> None:
    assert _spelling("قبول الطلاب فيها " * 9).correct("الطالب", "قبول", "فيها") is None


def test_repair_changes_title_body_and_articles_and_keeps_the_input() -> None:
    good = _Law("قانون", "خلال مدة " * 20, (("1", "خلال مدة"),))
    bad = _Law("مهلة خالل السنة", "نص خالل 30 يوما", (("1", "خالل 30 يوما"),))
    repaired = repair_corpus_spelling([good, bad])
    assert repaired[0] is good
    assert repaired[1] == _Law("مهلة خلال السنة", "نص خلال 30 يوما", (("1", "خلال 30 يوما"),))
    assert bad.body == "نص خالل 30 يوما"


# --- the check for lost text ----------------------------------------------------


def test_law_size_counts_articles_numbers_and_words() -> None:
    size = law_size([("1", "نص من ثلاث"), ("12مكرر", "نص"), ("unsplit", "نص")])
    assert size == LawSize(articles=3, highest_article=12, words=5)


def test_gaps_list_only_laws_with_many_missing_numbers() -> None:
    sizes = {
        "LAW-GAP": LawSize(articles=20, highest_article=45, words=900),
        "LAW-ONE": LawSize(articles=99, highest_article=100, words=900),
        "LAW-FULL": LawSize(articles=10, highest_article=10, words=900),
    }
    assert [gap["law_id"] for gap in find_number_gaps(sizes)] == ["LAW-GAP"]


def test_losses_list_fewer_articles_fewer_words_and_removed_laws() -> None:
    before = {name: LawSize(10, 10, 100) for name in ("ARTICLES", "WORDS", "GONE", "SAME", "MORE")}
    now = {
        "ARTICLES": LawSize(9, 10, 100),
        "WORDS": LawSize(10, 10, 40),
        "SAME": LawSize(10, 10, 100),
        "MORE": LawSize(11, 11, 130),
        "NEW": LawSize(1, 1, 1),
    }
    losses = find_losses(before, now)
    assert [loss["law_id"] for loss in losses] == ["GONE", "WORDS", "ARTICLES"]
    assert [loss["removed"] for loss in losses] == [True, False, False]


def _database(path: Path, laws: dict[str, list[tuple[str, str]]]) -> Path:
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE laws (id TEXT)")
    conn.execute(
        "CREATE TABLE law_article_versions (law_id TEXT, article_number TEXT, version INT, text_ar TEXT)"
    )
    for law_id, articles in laws.items():
        conn.execute("INSERT INTO laws VALUES (?)", (law_id,))
        conn.executemany(
            "INSERT INTO law_article_versions VALUES (?, ?, 1, ?)",
            [(law_id, number, text) for number, text in articles],
        )
    conn.commit()
    conn.close()
    return path


def test_review_compares_two_databases(tmp_path: Path) -> None:
    old = _database(tmp_path / "old.sqlite", {"LAW-1": [("1", "نص طويل هنا"), ("2", "نص")]})
    new = _database(tmp_path / "new.sqlite", {"LAW-1": [("1", "نص")], "LAW-2": []})
    review = review_corpus(new, old)
    assert review["compared_with"] == str(old)
    assert [loss["law_id"] for loss in review["smaller_than_before"]] == ["LAW-1"]
    assert read_law_sizes(new)["LAW-2"] == LawSize(0, 0, 0)


def test_review_without_a_previous_version_lists_gaps_only(tmp_path: Path) -> None:
    new = _database(tmp_path / "new.sqlite", {"LAW-1": [("1", "نص"), ("40", "نص")]})
    review = review_corpus(new, tmp_path / "missing.sqlite")
    assert review["compared_with"] == ""
    assert review["smaller_than_before"] == []
    assert [gap["law_id"] for gap in review["article_number_gaps"]] == ["LAW-1"]


def test_a_law_that_lost_most_of_its_text_blocks_the_replacement() -> None:
    before = {"LAW-CUT": LawSize(104, 104, 9014), "LAW-TRIM": LawSize(10, 10, 100)}
    now = {"LAW-CUT": LawSize(1, 1, 99), "LAW-TRIM": LawSize(10, 10, 95)}
    losses = find_losses(before, now)
    assert severe_losses(losses) == ["LAW-CUT"]
    report = IngestReport(started_at="", content_review={"smaller_than_before": losses})
    assert "LAW-CUT" in _replacement_blockers(report, accept_losses=False)[0]
    assert _replacement_blockers(report, accept_losses=True) == []


def test_a_source_that_fails_blocks_the_replacement() -> None:
    report = IngestReport(started_at="", prepare_errors=[{"path": "a.pdf", "reason": "x"}])
    assert _replacement_blockers(report, accept_losses=True)
