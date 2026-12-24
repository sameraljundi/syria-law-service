"""List the laws a person should look at before a new import is accepted.

A rebuild can lose text without any error: a heading that is read as a citation
joins two articles, and a rule that drops page furniture can drop a law's last
pages. Both leave a trace that can be counted. This module counts, it does not
judge: a law on the list may be right.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

_NUMBER_RE = re.compile(r"^\d+")
# "Much larger": at least this many numbers missing, and this share of the law.
_MIN_MISSING = 2
_MIN_MISSING_SHARE = 0.05
_MIN_KEPT_SHARE = 0.5


@dataclass(frozen=True)
class LawSize:
    """How much text one law holds."""

    articles: int
    highest_article: int
    words: int

    @property
    def missing_numbers(self) -> int:
        return max(0, self.highest_article - self.articles)

    @property
    def has_number_gap(self) -> bool:
        missing = self.missing_numbers
        return missing >= _MIN_MISSING and missing >= _MIN_MISSING_SHARE * self.highest_article


def law_size(articles: Iterable[tuple[str, str]]) -> LawSize:
    """Measure a law from its (article number, text) pairs."""
    pairs = list(articles)
    numbers = [int(match.group(0)) for number, _ in pairs if (match := _NUMBER_RE.match(number))]
    return LawSize(
        articles=len({number for number, _ in pairs}),
        highest_article=max(numbers, default=0),
        words=sum(len(text.split()) for _, text in pairs),
    )


def read_law_sizes(db_path: Path) -> dict[str, LawSize]:
    """Measure every law in a corpus database, using the first version of each article."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT laws.id, versions.article_number, versions.text_ar
            FROM laws
            LEFT JOIN law_article_versions AS versions
              ON versions.law_id = laws.id AND versions.version = 1
            """
        ).fetchall()
    finally:
        conn.close()
    articles: dict[str, list[tuple[str, str]]] = {}
    for law_id, number, text in rows:
        found = articles.setdefault(law_id, [])
        if number is not None:
            found.append((number, text or ""))
    return {law_id: law_size(found) for law_id, found in articles.items()}


def find_number_gaps(sizes: Mapping[str, LawSize]) -> list[dict[str, Any]]:
    """Laws whose highest article number is much larger than their article count."""
    gaps = [
        {"law_id": law_id, **asdict(size), "missing_numbers": size.missing_numbers}
        for law_id, size in sizes.items()
        if size.has_number_gap
    ]
    return sorted(gaps, key=lambda gap: (-gap["missing_numbers"], gap["law_id"]))


def find_losses(
    previous: Mapping[str, LawSize], current: Mapping[str, LawSize]
) -> list[dict[str, Any]]:
    """Laws that are gone, or hold fewer articles or words than in the previous version."""
    losses: list[dict[str, Any]] = []
    for law_id, before in previous.items():
        now = current.get(law_id, LawSize(articles=0, highest_article=0, words=0))
        if now.articles >= before.articles and now.words >= before.words:
            continue
        losses.append(
            {
                "law_id": law_id,
                "removed": law_id not in current,
                "articles_before": before.articles,
                "articles_now": now.articles,
                "words_before": before.words,
                "words_now": now.words,
            }
        )
    return sorted(losses, key=lambda loss: (loss["words_now"] - loss["words_before"], loss["law_id"]))


def severe_losses(losses: Iterable[Mapping[str, Any]]) -> list[str]:
    """Laws that are gone or kept less than half of their words. These block a replacement."""
    return [
        loss["law_id"]
        for loss in losses
        if loss["removed"] or loss["words_now"] < _MIN_KEPT_SHARE * loss["words_before"]
    ]


def review_corpus(new_db: Path, previous_db: Path | None) -> dict[str, Any]:
    """Return both lists for the import report. Without a previous version only gaps are listed."""
    current = read_law_sizes(new_db)
    has_previous = previous_db is not None and previous_db.exists()
    losses = find_losses(read_law_sizes(previous_db), current) if has_previous else []
    return {
        "compared_with": str(previous_db) if has_previous else "",
        "article_number_gaps": find_number_gaps(current),
        "smaller_than_before": losses,
    }
