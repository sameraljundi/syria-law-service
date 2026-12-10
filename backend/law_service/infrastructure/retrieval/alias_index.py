"""DB-backed legal alias and citation resolver (zero dependency on static manifest JSON files)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from law_service.domain import LawRepositoryPort
from law_service.infrastructure.persistence.mappers import normalize_alias_key
from law_service.infrastructure.retrieval.citation_parser import (
    extract_article_number,
    parse_citations,
)


@dataclass(frozen=True)
class ResolvedExactRef:
    """Authoritative canonical `law_id` (and optional `article_number`) resolved from a query."""

    law_id: str
    article_number: Optional[str] = None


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
            matched_id: Optional[str] = None
            for alias_cand in parsed.alias_candidates:
                hit = repo.resolve_alias(alias_cand)
                if hit:
                    matched_id = hit
                    break
            if matched_id is None and parsed.law_id_hint:
                law = repo.get_by_id(parsed.law_id_hint)
                if law is not None:
                    matched_id = law.id.value
            if matched_id:
                _add(matched_id, parsed.article_number)

        # 2. Full-query exact alias lookup (e.g., "Syrian Investment Law", "قانون الاستثمار الجديد")
        direct = repo.resolve_alias(query)
        if direct:
            _add(direct, extract_article_number(query))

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
                    cid = repo.resolve_alias(phrase)
                    if cid:
                        _add(cid, art_num)
                        return resolved

        return resolved
