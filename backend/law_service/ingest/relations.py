"""Detect amendment, repeal, replacement, and citation links without rewriting article text.

Each citation is read together with the words that govern it. A repeal of the
cited law itself is `repeals`. A repeal of one article, one item, or one fee of
that law changes the law but leaves it in force, so it is `amends`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from law_service.domain import RelationType
from law_service.ingest.application_period import DATE_PATTERN, normalise_clause_text
from law_service.ingest.identity import classify_kind
from law_service.ingest.law_names import LawNames
from law_service.ingest.relation_grammar import (
    Change,
    Governor,
    article_numbers,
    cited_articles,
    read_governor,
)

_KIND = (
    r"(?:ال)?(?:مرسوم\s+(?:التشريعي|الاشتراعي|االشتراعي|تشريعي|اشتراعي)|"
    r"قرار\s+بقانون|قانون|مرسوم|قرار)"
)
_YEAR = r"(?:19|20)\d{2}"
_TARGET_RE = re.compile(
    rf"(?P<kind>{_KIND})"
    rf"(?:\s+رقم)?[\s/()]*(?P<num>\d{{1,5}})[\s/()]*"
    rf"(?:(?:لعام|لسنه|للعام|عام|سنه|/)[\s،,./()]*(?P<year>{_YEAR})(?!\d)[\s/)]*"
    rf"|(?:الصادر\s+|المورخ\s+)?(?:ب?تاريخ|في)[\s،,.]*(?P<date>{DATE_PATTERN}))"
)
# "قانون السير والمركبات رقم 31 لعام 2004": the name stands between kind and number.
_NAMED_RE = re.compile(
    r"(?<![\u0621-\u064a])(?:وال|بال|لل|ال|و|ب|ل)?(?P<kind>قانون)(?P<name>(?:\s+"
    r"(?!(?:ال)?(?:قانون|مرسوم|قرار|صادر\w*|تشريعي|ماده|مواد|معدل\w*|رقم)(?![\u0621-\u064a])|(?:من|في)\s)"
    r"[\u0621-\u064a]{2,}){1,9})\s+رقم[\s/()]*(?P<num>\d{1,4})[\s/()]*"
    rf"(?:(?:لعام|لسنه|للعام|عام)[\s،,./()]*(?P<year>{_YEAR})(?!\d)[\s/)]*"
    rf"|(?:الصادر\s+)?ب?تاريخ[\s،,.]*(?P<date>{DATE_PATTERN}))"
)
_CONTEXT = 420
_EVIDENCE = 80

_REL_RANK = {
    RelationType.REPEALS: 3,
    RelationType.SUPERSEDES: 3,
    RelationType.AMENDS: 2,
    RelationType.REFERS_TO: 1,
}
_CHANGE_TYPE = {
    Change.REPEAL: RelationType.REPEALS,
    Change.REPLACE: RelationType.SUPERSEDES,
    Change.AMEND: RelationType.AMENDS,
}


@dataclass(frozen=True)
class RelationCandidate:
    relation_type: RelationType
    target_law_id: Optional[str]
    target_articles: tuple[str, ...]
    evidence: str
    whole_law: bool
    resolved: bool
    reason: str = ""


@dataclass
class RelationScan:
    candidates: list[RelationCandidate] = field(default_factory=list)
    unresolved: list[RelationCandidate] = field(default_factory=list)


@dataclass(frozen=True)
class _Citation:
    target_id: str
    year: int
    start: int
    end: int


def _year_of(law_id: str) -> Optional[int]:
    match = re.search(rf"-({_YEAR})$", law_id or "")
    return int(match.group(1)) if match else None


def _cited_year(match: re.Match[str]) -> str:
    return match.group("year") or re.search(_YEAR, match.group("date")).group(0)


def _named_citations(text: str, names: LawNames) -> list[_Citation]:
    found: list[_Citation] = []
    for match in _NAMED_RE.finditer(text):
        number, year = int(match.group("num")), int(_cited_year(match))
        target = names.resolve(name=match.group("name"), number=number, year=year)
        if target:
            found.append(_Citation(target, year, match.start("kind"), match.end()))
    return found


def _citations(text: str, names: LawNames) -> list[_Citation]:
    found = _named_citations(text, names)
    for match in _TARGET_RE.finditer(text):
        year = _cited_year(match)
        _inst, prefix, _label, _authority = classify_kind(match.group("kind"))
        found.append(
            _Citation(
                target_id=f"{prefix}-{int(match.group('num'))}-{year}",
                year=int(year),
                start=match.start(),
                end=match.end(),
            )
        )
    return sorted(found, key=lambda citation: citation.start)


def _candidate(
    citation: _Citation,
    governor: Governor,
    *,
    text: str,
    known: set[str],
    source_year: Optional[int],
) -> RelationCandidate:
    relation = _CHANGE_TYPE.get(governor.change, RelationType.REFERS_TO)
    # A law cannot change one that was made after it.
    if source_year is not None and citation.year > source_year:
        relation = RelationType.REFERS_TO
    if relation == RelationType.AMENDS:
        articles = article_numbers(governor.object_text)
    elif relation == RelationType.REFERS_TO:
        articles = cited_articles(text, citation.start)
    else:
        articles = ()
    resolved = citation.target_id in known
    evidence = text[max(0, citation.start - _EVIDENCE) : citation.end + _EVIDENCE]
    return RelationCandidate(
        relation_type=relation,
        target_law_id=citation.target_id if resolved else None,
        target_articles=articles,
        evidence=evidence.strip()[:240],
        whole_law=relation in {RelationType.REPEALS, RelationType.SUPERSEDES},
        resolved=resolved,
        reason="" if resolved else f"unresolved target {citation.target_id}",
    )


def extract_relation_candidates(
    *,
    source_law_id: str,
    title_ar: str,
    body: str,
    known_ids: Iterable[str],
    names: Optional[LawNames] = None,
) -> RelationScan:
    """Find change links and citations in a title and body.

    `amends` / `repeals` are stored only when a verb of change governs the cited
    law. Other resolved citations are stored as `refers_to`. With `names`, laws
    that are cited by name are found too.
    """
    names = names or LawNames({})
    known = set(known_ids)
    source_year = _year_of(source_law_id)
    scan = RelationScan()
    for blob, in_title in ((title_ar, True), (body, False)):
        text = normalise_clause_text(blob)
        citations = _citations(text, names)
        for index, citation in enumerate(citations):
            if citation.target_id == source_law_id:
                continue
            earlier = [(item.start, item.end) for item in citations[:index]]
            governor = read_governor(
                text,
                start=citation.start,
                end=citation.end,
                earlier=[span for span in earlier if span[0] >= citation.start - _CONTEXT],
                window=_CONTEXT,
                in_title=in_title,
            )
            candidate = _candidate(
                citation, governor, text=text, known=known, source_year=source_year
            )
            if candidate.resolved:
                scan.candidates.append(candidate)
            elif candidate.relation_type != RelationType.REFERS_TO:
                scan.unresolved.append(candidate)

    scan.candidates = _merge_candidates(scan.candidates)
    scan.unresolved = _merge_candidates(scan.unresolved)
    return scan


def _merge_candidates(items: list[RelationCandidate]) -> list[RelationCandidate]:
    """Keep the strongest link to each law, with the articles that link names."""
    merged: dict[tuple[str, bool], RelationCandidate] = {}
    for item in items:
        key = (item.target_law_id or item.reason, item.resolved)
        kept = merged.get(key)
        if kept is None:
            merged[key] = item
            continue
        rank, kept_rank = _REL_RANK[item.relation_type], _REL_RANK[kept.relation_type]
        if rank > kept_rank:
            merged[key] = item
        elif rank == kept_rank:
            articles = tuple(sorted({*kept.target_articles, *item.target_articles}, key=int))
            merged[key] = RelationCandidate(
                relation_type=kept.relation_type,
                target_law_id=kept.target_law_id,
                target_articles=articles,
                evidence=kept.evidence if len(kept.evidence) >= len(item.evidence) else item.evidence,
                whole_law=kept.whole_law,
                resolved=kept.resolved,
                reason=kept.reason or item.reason,
            )
    return list(merged.values())
