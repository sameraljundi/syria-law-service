"""Bilingual Arabic/English legal citation & article reference parser."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from law_service.infrastructure.persistence.mappers import normalize_alias_key

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# Direct canonical IDs such as LAW-18-2021, LEG-DECREE-9-2024, CAB-RES-5-2024, CONST-2012
_CANONICAL_ID_PATTERN = re.compile(
    r"\b((?:LAW|DECREE|LEG-DECREE|PRES-DEC|CAB-RES|CONST|REG)-[A-Z0-9._-]+)\b",
    re.I,
)

# Bilingual instrument + number + year:
#   "Law 18/2021", "Law No. 18 of 2021", "Legislative Decree 9/2024",
#   "قانون 18 لعام 2021", "القانون رقم ١٨ لعام ٢٠٢١", "المرسوم التشريعي رقم ٩ لعام ٢٠٢٤"
_INSTRUMENT_NUM_YEAR_RE = re.compile(
    r"(?P<kind>"
    r"legislative\s+decree|presidential\s+decree|cabinet\s+resolution|"
    r"investment\s+law|law|decree|resolution|regulation|"
    r"المرسوم\s+التشريعي|مرسوم\s+تشريعي|المرسوم\s+الرئاسي|مرسوم\s+رئاسي|"
    r"قرار\s+مجلس\s+الوزراء|القانون|قانون|المرسوم|مرسوم|لائحة"
    r")"
    r"(?:\s+[^\d\s/]{1,20}){0,2}?"
    r"\s*(?:رقم|no\.?|#|№)?\s*(?P<num>\d{1,5})"
    r"\s*(?:/|\\|لعام|لسنة|\s+of\s+|\s+for\s+year\s+)\s*(?P<year>(?:19|20)\d{2})",
    re.I,
)

# Article designator: "Article 14", "Art. 14-bis", "المادة 14", "مادة ١٤ مكرر"
_ARTICLE_REF_RE = re.compile(
    r"(?:article|art\.?|المادة|مادة)\s*(?:رقم|#|№)?\s*"
    r"(?P<art>\d{1,4}(?:\s*(?:-?\s*bis|مكرر))?)",
    re.I,
)


@dataclass(frozen=True)
class ParsedCitation:
    """Extracted structured legal citation candidates from a natural-language query."""

    raw_match: str
    law_id_hint: Optional[str] = None
    number: Optional[str] = None
    year: Optional[int] = None
    article_number: Optional[str] = None
    alias_candidates: tuple[str, ...] = ()


def _clean_article_token(raw_art: str) -> str:
    ascii_art = raw_art.translate(_DIGIT_MAP).strip()
    if "مكرر" in ascii_art or "bis" in ascii_art.lower():
        num_match = re.match(r"^(\d+)", ascii_art)
        if num_match:
            return f"{num_match.group(1)}-bis"
    return re.sub(r"\s+", "", ascii_art)


def extract_article_number(query: str) -> Optional[str]:
    """Extract first explicit article designator from an Arabic or English query."""
    if not query:
        return None
    normalized = query.translate(_DIGIT_MAP)
    m = _ARTICLE_REF_RE.search(normalized)
    if not m:
        return None
    return _clean_article_token(m.group("art"))


def parse_citations(query: str) -> list[ParsedCitation]:
    """Extract explicit canonical IDs and bilingual Law/Decree + Article references from `query`."""
    if not query or not query.strip():
        return []

    ascii_query = query.translate(_DIGIT_MAP)
    article_num = extract_article_number(ascii_query)
    results: list[ParsedCitation] = []
    seen_keys: set[str] = set()

    # 1. Explicit canonical IDs
    for m in _CANONICAL_ID_PATTERN.finditer(ascii_query):
        cid = m.group(1).upper()
        key = f"cid:{cid}:{article_num or ''}"
        if key not in seen_keys:
            seen_keys.add(key)
            results.append(
                ParsedCitation(
                    raw_match=m.group(0),
                    law_id_hint=cid,
                    article_number=article_num,
                    alias_candidates=(normalize_alias_key(cid),),
                )
            )

    # 2. Instrument + Number + Year patterns
    for m in _INSTRUMENT_NUM_YEAR_RE.finditer(ascii_query):
        kind_raw = m.group("kind").strip().lower()
        num = m.group("num").strip()
        year = int(m.group("year"))
        key = f"ny:{kind_raw}:{num}/{year}:{article_num or ''}"
        if key in seen_keys:
            continue
        seen_keys.add(key)

        candidates = [
            normalize_alias_key(m.group(0)),
            f"{num}/{year}",
        ]
        if any(k in kind_raw for k in ("decree", "مرسوم")):
            candidates.extend(
                [
                    f"decree {num}/{year}",
                    f"legislative decree {num}/{year}",
                    f"مرسوم {num}/{year}",
                    f"مرسوم تشريعي {num}/{year}",
                    f"مرسوم رقم {num} لعام {year}",
                ]
            )
            id_guesses = (
                f"LEG-DECREE-{num}-{year}",
                f"DECREE-{num}-{year}",
                f"PRES-DEC-{num}-{year}",
            )
        elif any(k in kind_raw for k in ("cabinet", "مجلس الوزراء", "resolution")):
            candidates.extend([f"cabinet resolution {num}/{year}"])
            id_guesses = (f"CAB-RES-{num}-{year}",)
        else:
            candidates.extend(
                [
                    f"law {num}/{year}",
                    f"law {num} of {year}",
                    f"قانون {num}/{year}",
                    f"قانون {num} لعام {year}",
                    f"قانون رقم {num} لعام {year}",
                ]
            )
            id_guesses = (f"LAW-{num}-{year}",)

        dedup_aliases = tuple(
            dict.fromkeys(normalize_alias_key(c) for c in (*candidates, *id_guesses) if c)
        )
        results.append(
            ParsedCitation(
                raw_match=m.group(0),
                law_id_hint=id_guesses[0],
                number=num,
                year=year,
                article_number=article_num,
                alias_candidates=dedup_aliases,
            )
        )

    return results
