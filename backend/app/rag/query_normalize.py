# backend/app/rag/query_normalize.py
"""Deterministic query normalization before routing (no LLM)."""

from __future__ import annotations

import re

# Common typos and plural forms seen in investor queries
_TOKEN_REPLACEMENTS: dict[str, str] = {
    "properties": "property",
    "marsooms": "decree",
    "marsoom": "decree",
    "decrees": "decree",
    "laws": "law",
    "manfuacturing": "manufacturing",
    "manufacturings": "manufacturing",
    "invetsment": "investment",
    "investements": "investment",
    "investments": "investment",
    "agricultures": "agriculture",
    "agricultural": "agriculture",
    "foreigners": "foreign",
    "non-syrians": "non-syrian",
    "nonsyrian": "non-syrian",
    "non syrian": "non-syrian",
    "summurize": "summarize",
    "summurise": "summarize",
    "summarize": "summarize",
    "summarise": "summarize",
    "briefly": "brief",
}

_AR_NORMALIZATIONS = (
    (re.compile(r"العقارات"), "property"),
    (re.compile(r"عقارات"), "property"),
    (re.compile(r"الملكية"), "property"),
    (re.compile(r"ملكية"), "property"),
    (re.compile(r"أجنبي|أجانب|اجنبي|اجانب"), "foreign"),
    (re.compile(r"غير\s+سوري"), "non-syrian"),
    (re.compile(r"استثمار"), "investment"),
    (re.compile(r"زراع"), "agriculture"),
    (re.compile(r"صناع"), "manufacturing"),
    (re.compile(r"مراسيم|مرسوم"), "decree"),
    (re.compile(r"قوانين|قانون"), "law"),
    (re.compile(r"الحدود|حدودية|حدود"), "border"),
    (re.compile(r"لخص|ملخص"), "summarize"),
)


def normalize_query(query: str) -> str:
    """Normalize typos, plurals, and add English topic tokens for Arabic queries."""
    if not query.strip():
        return query

    text = query.strip()
    text = re.sub(r"\s+", " ", text)
    
    # Strip optional "رقم" in citations to improve exact matching against catalog
    text = re.sub(r"(قانون|مرسوم|مرسوم تشريعي|المرسوم التشريعي|المرسوم|القانون)\s+رقم\s+", r"\1 ", text)

    # English token fixes (word boundaries)
    def _repl_word(m: re.Match) -> str:
        word = m.group(0).lower()
        return _TOKEN_REPLACEMENTS.get(word, m.group(0))

    text = re.sub(r"[A-Za-z]+", _repl_word, text)

    extras: list[str] = []
    for pattern, token in _AR_NORMALIZATIONS:
        if pattern.search(text):
            extras.append(token)

    if extras:
        text = f"{text} {' '.join(sorted(set(extras)))}"

    return text.strip()


def normalized_tokens(query: str) -> set[str]:
    """Lowercase token set from normalized query."""
    q = normalize_query(query).lower()
    return {t for t in re.split(r"[^\w\u0600-\u06FF]+", q) if len(t) > 2}
