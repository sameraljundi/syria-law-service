"""Mark articles that hold lines whose letters the PDF lost.

Some PDFs give a part of their letters no Unicode value, so a line reads
"ثة تفت ش ة الت ق ق". The letters cannot be recovered from the file. Nothing is
removed, because a short line of real text can look the same. The marker tells a
reader to open the source before quoting the article.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

from law_service.ingest.html_source import HTML_TEXT_MARKER

if TYPE_CHECKING:
    from law_service.ingest.pipeline import PreparedLaw

BROKEN_LETTERS_MARKER = "broken_letters"
BROKEN_ARTICLE_PREFIX = "broken_letters_article:"

_WORD_RE = re.compile(r"[\u0621-\u064a]+")
_MARKS_RE = re.compile(r"[\u0640\u064b-\u0652\u0670]")
_DATE_LINE_RE = re.compile(r"دمشق|الموافق|الموفق|\d{4}\s*[-/]")
_MIN_WORDS = 5
_SHORT_WORD = 2
_MIN_SHORT_SHARE = 0.6
_REAL_SHORT_WORDS = frozenset("من في أو لا به له هو هي عن ما كل أي إن أن لم قد مع بل ثم إذ لو هل لن كي ذو ذي أب أخ يد".split())
_MIN_PIECES_SHARE = 0.4


def is_broken_line(line: str) -> bool:
    """True when most words of a line are only one or two letters long."""
    if _DATE_LINE_RE.search(line):
        return False
    words = _WORD_RE.findall(_MARKS_RE.sub("", line))
    if len(words) < _MIN_WORDS:
        return False
    short = [word for word in words if len(word) <= _SHORT_WORD]
    pieces = [word for word in short if word not in _REAL_SHORT_WORDS]
    return len(short) / len(words) >= _MIN_SHORT_SHARE and len(pieces) / len(words) >= _MIN_PIECES_SHARE


def broken_letter_keywords(articles: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    """Return the marker, and one keyword for each article with a broken line."""
    numbers = [
        number for number, text in articles if any(is_broken_line(line) for line in text.split("\n"))
    ]
    if not numbers:
        return ()
    return (BROKEN_LETTERS_MARKER, *(f"{BROKEN_ARTICLE_PREFIX}{number}" for number in numbers))


def mark_broken_letters(laws: list[PreparedLaw]) -> list[PreparedLaw]:
    """Add the marker to every law that holds a broken line. No text changes."""
    marked = []
    for law in laws:
        # Text from the HTML page never went through a PDF, so a line of short words is real.
        from_html = HTML_TEXT_MARKER in law.keywords
        found = () if from_html else broken_letter_keywords(law.articles)
        marked.append(replace(law, keywords=(*law.keywords, *found)) if found else law)
    return marked
