"""Find laws whose saved page holds the text of another law.

The parliament page of Legislative Decree 21/2016 (consular fees) prints the text of
Legislative Decree 27/2016 (study missions). The title tells which law the text fits.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING, Optional

from law_service.ingest.articles import UNSPLIT_ARTICLE_NUMBER

if TYPE_CHECKING:
    from law_service.ingest.pipeline import PreparedLaw

SAME_TEXT_PREFIX = "same_text_as:"
WRONG_TEXT_PREFIX = "wrong_source_text:"

_NOT_LETTERS_RE = re.compile(r"[^\u0621-\u064a0-9]")
_WORD_RE = re.compile(r"[\u0621-\u064a]{4,}")
_PREFIX_RE = re.compile(r"^(?:وال|بال|لل|ال|و|ب|ل)")
_GENERIC_STEMS = frozenset(
    {"مرسوم", "تشريعي", "قانون", "قرار", "لعام", "عام", "متضمن", "قاضي", "خاص", "جمهورية", "عربية", "سورية", "رئيس", "يصدر"}
)
_MIN_SHARED_LETTERS = 150
# The title of 27/2016 shares 44% of its words with the text, and the title of 21/2016 none.
_OWNER_FIT = 0.3
_STRANGER_FIT = 0.1


def _stems(text: str) -> frozenset[str]:
    return frozenset(_PREFIX_RE.sub("", word) for word in _WORD_RE.findall(text)) - _GENERIC_STEMS


def _title_fit(law: PreparedLaw) -> Optional[float]:
    """Return the share of the title's own words that the text uses, or None without such words."""
    words = _stems(law.title_ar)
    return len(words & _stems(law.body)) / len(words) if words else None


def _without_text(law: PreparedLaw, owner_id: str) -> PreparedLaw:
    dropped = ("start_date:", "end_date:", "unsplit", "missing_body", "quoted_article")
    issued = next((word.split(":", 1)[1] for word in law.keywords if word.startswith("issue_date:")), "")
    from_text = "start_date:in_force" in law.keywords
    kept = tuple(word for word in law.keywords if not word.startswith(dropped))
    return replace(
        law,
        body=law.title_ar,
        articles=((UNSPLIT_ARTICLE_NUMBER, law.title_ar),),
        unsplit=True,
        effective_from=date.fromisoformat(issued) if from_text and issued else law.effective_from,
        effective_to=None,
        article_notes=(),
        keywords=(*kept, "unsplit", "missing_body", f"{WRONG_TEXT_PREFIX}{owner_id}"),
    )


def _mark_group(group: list[PreparedLaw]) -> dict[str, PreparedLaw]:
    owner = max(group, key=lambda law: _title_fit(law) or 0.0)
    owner_fits = (_title_fit(owner) or 0.0) >= _OWNER_FIT
    marked: dict[str, PreparedLaw] = {}
    for law in group:
        others = [other.law_id for other in group if other is not law]
        fit = _title_fit(law)
        if law is not owner and owner_fits and fit is not None and fit <= _STRANGER_FIT:
            marked[law.law_id] = _without_text(law, owner.law_id)
        else:
            same = tuple(f"{SAME_TEXT_PREFIX}{other}" for other in others)
            marked[law.law_id] = replace(law, keywords=(*law.keywords, *same))
    wrong = {law_id for law_id, law in marked.items() if law.body == law.title_ar}
    if len(group) - len(wrong) == 1:
        # The other pages were wrong, so the owner shares its text with no law.
        marked[owner.law_id] = owner
    return marked


def mark_shared_texts(laws: list[PreparedLaw]) -> list[PreparedLaw]:
    """Drop a text that belongs to another law, and link laws stored twice."""
    groups: dict[str, list[PreparedLaw]] = defaultdict(list)
    for law in laws:
        letters = _NOT_LETTERS_RE.sub("", law.body)
        if len(letters) >= _MIN_SHARED_LETTERS:
            groups[letters].append(law)
    marked: dict[str, PreparedLaw] = {}
    for group in groups.values():
        if len(group) > 1:
            marked.update(_mark_group(group))
    return [marked.get(law.law_id, law) for law in laws]
