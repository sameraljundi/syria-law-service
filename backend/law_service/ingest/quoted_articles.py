"""Find articles of other laws that an amending law quotes as replacement text.

Law 3/2001 says "تعدل المادة 11 من قانون العمل ... وتصبح على النحو التالي: المادة 11 ...".
That article 11 belongs to the Labour Law. The splitter stores it under Law 3/2001,
so the law is marked and consumers can avoid citing it as the law's own article.
"""
from __future__ import annotations

import re
from collections import Counter

from law_service.ingest.application_period import normalise_clause_text
from law_service.ingest.articles import article_sections
from law_service.ingest.relation_grammar import article_numbers

QUOTED_ARTICLES_MARKER = "quoted_articles"
QUOTED_ARTICLE_PREFIX = "quoted_article:"

_L = r"\u0621-\u064a"
_CHANGE_RE = re.compile(
    rf"(?<![{_L}])[ولف]?(?:[يت]\s?ع\s?د\s?ل|[يت]ضاف|[يت]ستبدل|[يت]ستعاض|[يت]صبح(?:ان|ون)?|[يت]صحح|[يت]لغي|الغي|عدلت|اضيف(?:ت)?|تعديل|اضافه)(?![{_L}])"
)
_ARTICLE_WORD_RE = re.compile(r"ماده|الماد|المواد|مواد")
# The sentence stops here, and the new text follows under its own heading.
_OPENS_NEW_TEXT_RE = re.compile(
    r"(?:التالي\w*|الات[يه]\w*|يلي|ياتي|نص\w*|النحو|الشكل|وفق|الصيغه|:)[^\u0621-\u064a\d]*(?:[\u0621-\u064a]?[^\u0621-\u064a\d]*)$"
)
_ENACTING_FORMULA_RE = re.compile(r"(?:يرسم|يصدر|يقرر|قرر)\s*ما\s*(?:يلي|ياتي)\W*$")
# These articles close every law, so they are never quoted text.
_CLOSING_ARTICLE_RE = re.compile(
    r"\W*(?:ينشر\s+هذا|يعمل\s+بهذا|يصدر\s+\S+(?:\s+\S+){0,6}\s+التعليمات\s+التنفيذيه|تصدر\s+التعليمات\s+التنفيذيه)"
)
_INTRODUCTION_WINDOW = 600


def _change_sentences(text: str) -> str:
    """Return folded text from its first change of an article onwards."""
    for match in _CHANGE_RE.finditer(text):
        if _ARTICLE_WORD_RE.search(text, match.start()):
            return text[match.start() :]
    return ""


def _announces_new_text(before: str) -> bool:
    """True when the text before a heading ends by announcing replacement text."""
    text = normalise_clause_text(before)[-_INTRODUCTION_WINDOW:]
    if _ENACTING_FORMULA_RE.search(text) or not _OPENS_NEW_TEXT_RE.search(text):
        return False
    return bool(_change_sentences(text))


def _named_articles(before: str) -> frozenset[str]:
    changes = _change_sentences(normalise_clause_text(before))
    return frozenset(article_numbers(changes.replace("برقم", "رقم")))


def _base_number(number: str) -> int:
    match = re.match(r"\d+", number)
    return int(match.group(0)) if match else 0


def find_quoted_articles(body: str) -> tuple[str, ...]:
    """Return the stored article numbers that hold text of another law.

    The law's own articles run 1, 2, 3. A heading outside that order is quoted when
    the words before it announce new text, or when the law's current article names it.
    """
    sections = article_sections(body)
    left = Counter(section.number for section in sections)
    quoted: list[str] = []
    named: frozenset[str] = frozenset()
    last_own = 0
    inside = False
    # "تعدل المواد الآتية ... على النحو الآتي" in the preamble: the law has no numbers of its own.
    all_quoted = bool(sections) and _announces_new_text(sections[0].before)
    for section in sections:
        number = section.number
        base = _base_number(number)
        left[number] -= 1
        named = named | _named_articles(section.before)
        announced = _announces_new_text(section.before)
        if _CLOSING_ARTICLE_RE.match(normalise_clause_text(section.text)):
            inside = False
        elif all_quoted:
            inside = True
        elif number == str(last_own + 1):
            # The law's own next article, unless this number is also the quoted one.
            inside = (inside or announced) and number in named and left[number] > 0
        else:
            inside = inside or announced or str(base) in named
        if inside:
            quoted.append(number)
            named = named - {number}
        else:
            named = frozenset()
            # A second article 1 starts an annex or another decision with its own numbers.
            last_own = base if base == 1 else max(last_own, base)
    return tuple(dict.fromkeys(quoted))


def quoted_article_keywords(body: str) -> tuple[str, ...]:
    """Return the marker of a law that quotes articles, and one keyword for each number."""
    numbers = find_quoted_articles(body)
    if not numbers:
        return ()
    return (QUOTED_ARTICLES_MARKER, *(f"{QUOTED_ARTICLE_PREFIX}{number}" for number in numbers))
