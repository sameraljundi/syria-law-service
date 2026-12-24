"""Bilingual Arabic/English legal citation & article reference parser."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from law_service.domain import InstrumentType

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# Direct canonical IDs such as LAW-18-2021, LEG-DECREE-9-2024, CAB-RES-5-2024, CONST-2012
_CANONICAL_ID_PATTERN = re.compile(
    r"\b((?:LAW|DECREE|LEG-DECREE|PRES-DEC|CAB-RES|CONST|REG)-[A-Z0-9._-]+)\b",
    re.I,
)

# Bilingual instrument + number + year:
#   "Law 18/2021", "Law No. 18 of 2021", "Legislative Decree 9/2024",
#   "قانون 18 لعام 2021", "القانون رقم ١٨ لعام ٢٠٢١", "المرسوم التشريعي رقم ٩ لعام ٢٠٢٤"
# An Arabic kind may carry the article and joined prefixes ("بالقانون", "وللمرسوم"), but a kind
# inside another word ("الاستقرار", "bylaw") is not a kind.
_JOINED = r"[وفبلك]{0,3}(?:ال)?"
_KIND = (
    r"(?<!\w)(?P<kind>"
    r"legislative\s+decree|presidential\s+decree|cabinet\s+resolution|"
    r"investment\s+law|law|decree|resolution|regulation|decision|"
    rf"{_JOINED}(?:مرسوم\s+(?:ال)?(?:تشريعي|رئاسي)|قرار\s+مجلس\s+الوزراء|قانون|مرسوم|قرار|لائحة)"
    r")"
)
_NUM_YEAR = (
    r"\s*(?:رقم|no\.?|#|№)?\s*(?P<num>\d{1,5})"
    r"\s*(?:/|\\|لعام|لسنة|\s+of\s+|\s+for\s+year\s+)\s*(?P<year>(?:19|20)\d{2})"
)
# Up to two words may stand between the kind and the number ("قانون العقوبات رقم 148 لعام 1949"),
# unless one of them names another kind ("قانون تصديق المرسوم 13/2006" cites the decree)
_WORDS_BETWEEN = (
    rf"(?P<words>(?:\s+(?!(?:{_JOINED}(?:قانون|مرسوم|قرار)|law|decree)\b)[^\d\s/]{{1,20}}){{0,2}}?)"
)
_INSTRUMENT_NUM_YEAR_RE = re.compile(_KIND + _WORDS_BETWEEN + _NUM_YEAR, re.I)
_LAW_NAME_RE = re.compile(rf"(?:{_KIND})?{_NUM_YEAR}", re.I)

_CANONICAL_ID_PREFIX = {
    InstrumentType.PARLIAMENTARY_LAW: "LAW",
    InstrumentType.LEGISLATIVE_DECREE: "LEG-DECREE",
    InstrumentType.PRESIDENTIAL_DECREE: "PRES-DEC",
    InstrumentType.CABINET_RESOLUTION: "CAB-RES",
    InstrumentType.NATIONAL_REGULATION: "REG",
}

# Article designator: "Article 14", "Art. 14-bis", "المادة 14", "مادة ١٤ مكرر"
_ARTICLE_REF_RE = re.compile(
    r"(?:article|art\.?|المادة|مادة)\s*(?:رقم|#|№)?\s*"
    r"(?P<art>\d{1,4}(?:\s*(?:-?\s*bis|مكرر))?)",
    re.I,
)


def _plain(text: str) -> str:
    """ASCII digits and single spaces, so that a long run of spaces cannot slow the patterns down."""
    return " ".join(text.translate(_DIGIT_MAP).split())


@dataclass(frozen=True)
class ParsedCitation:
    """Extracted structured legal citation candidates from a natural-language query."""

    raw_match: str
    law_id_hint: Optional[str] = None
    number: Optional[str] = None
    year: Optional[int] = None
    article_number: Optional[str] = None
    # Every kind of instrument the wording allows, and the canonical ID the number has in each
    instrument_types: tuple[InstrumentType, ...] = ()
    law_id_candidates: tuple[str, ...] = ()


def _instrument_types_for_kind(kind: Optional[str], words: str) -> tuple[InstrumentType, ...]:
    """Kinds of instrument that a cited kind can mean; a number with no kind can mean any."""
    if not kind:
        return tuple(InstrumentType)
    text = kind.lower()

    def _names(*parts: str) -> bool:
        return any(part in text for part in parts)

    if _names("legislative", "تشريعي"):
        return (InstrumentType.LEGISLATIVE_DECREE,)
    if _names("presidential", "رئاسي"):
        return (InstrumentType.PRESIDENTIAL_DECREE,)
    if _names("decree", "مرسوم"):
        return (InstrumentType.LEGISLATIVE_DECREE, InstrumentType.PRESIDENTIAL_DECREE)
    if _names("cabinet", "مجلس"):
        return (InstrumentType.CABINET_RESOLUTION,)
    if _names("resolution", "decision", "قرار"):
        return (InstrumentType.CABINET_RESOLUTION, InstrumentType.NATIONAL_REGULATION)
    if _names("regulation", "لائحة"):
        return (InstrumentType.NATIONAL_REGULATION,)
    if words.strip() or _names("investment"):
        # A law cited by name may be a legislative decree ("القانون المدني رقم 84 لعام 1949")
        return (InstrumentType.PARLIAMENTARY_LAW, InstrumentType.LEGISLATIVE_DECREE)
    return (InstrumentType.PARLIAMENTARY_LAW,)


def _citation_of(
    raw_match: str,
    number: str,
    year: int,
    types: tuple[InstrumentType, ...],
    article_number: Optional[str],
) -> ParsedCitation:
    prefixes = [_CANONICAL_ID_PREFIX[kind] for kind in types if kind in _CANONICAL_ID_PREFIX]
    if {InstrumentType.LEGISLATIVE_DECREE, InstrumentType.PRESIDENTIAL_DECREE} & set(types):
        prefixes.append("DECREE")
    candidates = tuple(f"{prefix}-{number}-{year}" for prefix in prefixes)
    return ParsedCitation(
        raw_match=raw_match,
        law_id_hint=candidates[0],
        number=number,
        year=year,
        article_number=article_number,
        instrument_types=types,
        law_id_candidates=candidates,
    )


def as_legislative_decree(cited: ParsedCitation) -> Optional[ParsedCitation]:
    """`cited` as a legislative decree if it was cited as a law, because many are called one."""
    if cited.instrument_types != (InstrumentType.PARLIAMENTARY_LAW,):
        return None
    if cited.number is None or cited.year is None:
        return None
    types = (InstrumentType.LEGISLATIVE_DECREE,)
    return _citation_of(cited.raw_match, cited.number, cited.year, types, cited.article_number)


def parse_law_name(name: str) -> Optional[ParsedCitation]:
    """Parse `name` if all of it is a law number, with or without its kind ("Law 18/2021", "18/2021")."""
    match = _LAW_NAME_RE.fullmatch(_plain(name))
    if match is None:
        return None
    types = _instrument_types_for_kind(match["kind"], "")
    return _citation_of(match[0], match["num"], int(match["year"]), types, None)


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
    m = _ARTICLE_REF_RE.search(_plain(query))
    if not m:
        return None
    return _clean_article_token(m.group("art"))


def parse_citations(query: str) -> list[ParsedCitation]:
    """Extract explicit canonical IDs and bilingual Law/Decree + Article references from `query`."""
    if not query or not query.strip():
        return []

    ascii_query = _plain(query)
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
                    instrument_types=tuple(InstrumentType),
                    law_id_candidates=(cid,),
                )
            )

    # 2. Instrument + Number + Year patterns
    for m in _INSTRUMENT_NUM_YEAR_RE.finditer(ascii_query):
        key = f"ny:{m['kind'].lower()}{m['words'].lower()}:{m['num']}/{m['year']}:{article_num or ''}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        types = _instrument_types_for_kind(m["kind"], m["words"])
        results.append(_citation_of(m[0], m["num"], int(m["year"]), types, article_num))

    return results
