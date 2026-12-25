"""DB-backed legal alias and citation resolver (zero dependency on static manifest JSON files)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from law_service.domain import Law, LawRepositoryPort
from law_service.infrastructure.persistence.mappers import normalize_alias_key
from law_service.infrastructure.retrieval.citation_parser import (
    ParsedCitation,
    as_legislative_decree,
    extract_article_number,
    parse_citations,
    parse_law_name,
)


@dataclass(frozen=True)
class ResolvedExactRef:
    """Authoritative canonical `law_id` (and optional `article_number`) resolved from a query."""

    law_id: str
    article_number: Optional[str] = None


def _find_cited_laws(cited: ParsedCitation, repo: LawRepositoryPort) -> tuple[Law, ...]:
    # An ID outside the usual pattern is only known by the names registered for it
    names = (cited.raw_match, f"{cited.number}/{cited.year}") if cited.number else (cited.raw_match,)
    registered_ids = filter(None, map(repo.resolve_alias, names))
    laws = map(repo.get_by_id, dict.fromkeys((*cited.law_id_candidates, *registered_ids)))
    return tuple(
        law for law in laws if law is not None and law.instrument_type in cited.instrument_types
    )


def find_laws(name: str, repo: LawRepositoryPort) -> tuple[Law, ...]:
    """Every law that `name` can mean, empty when there is none.

    Registered names are unique in storage, so a number that several laws share is registered for
    only one of them. Numbers are therefore matched on kind, number and year, not on that entry.
    """
    cited = parse_law_name(name)
    if cited is not None:
        return _find_cited_laws(cited, repo)
    registered_id = repo.resolve_alias(name)
    law = repo.get_by_id(registered_id) if registered_id else None
    return (law,) if law is not None else ()


class DatabaseAliasResolver:
    """Resolve explicit citations, canonical IDs, and registered aliases directly via `LawRepositoryPort`."""

    def resolve_from_query(
        self,
        query: str,
        repo: LawRepositoryPort,
    ) -> list[ResolvedExactRef]:
        if not query or not query.strip():
            return []

        resolved: list[ResolvedExactRef] = []
        seen: set[tuple[str, Optional[str]]] = set()

        def _add(law_id: str, art: Optional[str]) -> None:
            pair = (law_id, art)
            if pair not in seen:
                seen.add(pair)
                resolved.append(ResolvedExactRef(law_id=law_id, article_number=art))

        # 1. Structured citations parsed from query
        for parsed in parse_citations(query):
            laws = _find_cited_laws(parsed, repo)
            decree = as_legislative_decree(parsed)
            if not laws and decree is not None:
                laws = _find_cited_laws(decree, repo)
            for law in laws:
                _add(law.id.value, parsed.article_number)

        # 2. Full-query exact alias lookup (e.g., "Syrian Investment Law", "قانون الاستثمار الجديد")
        for law in find_laws(query, repo):
            _add(law.id.value, extract_article_number(query))

        # 3. Sliding n-gram phrase lookup (2..6 tokens) when query wraps a named alias in a sentence
        if not resolved:
            norm_q = normalize_alias_key(query)
            tokens = [t.strip("?؟.,:;()[]\"'") for t in norm_q.split() if t.strip("?؟.,:;()[]\"'")]
            art_num = extract_article_number(query)
            max_window = min(6, len(tokens))
            for width in range(max_window, 1, -1):
                for start in range(0, len(tokens) - width + 1):
                    phrase = " ".join(tokens[start : start + width])
                    if len(phrase) < 6:
                        continue
                    if parse_law_name(phrase) is not None:
                        # Step 1 has read every cited number together with its kind
                        continue
                    cid = repo.resolve_alias(phrase)
                    if cid:
                        _add(cid, art_num)
                        return resolved

        return resolved
