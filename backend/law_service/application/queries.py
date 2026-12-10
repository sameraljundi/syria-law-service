"""Read-plane query objects for CQRS-lite query dispatch."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from law_service.domain import CitationRef, InstrumentType, LawSearchFilter


@dataclass(frozen=True)
class SearchLawsQuery:
    query: str
    as_of_date: Optional[date] = None
    domains: tuple[str, ...] = ()
    entity_id: Optional[str] = None
    instrument_types: tuple[InstrumentType, ...] = ()
    include_inactive: bool = False
    include_drafts: bool = False
    limit: int = 10

    def to_filter(self) -> LawSearchFilter:
        return LawSearchFilter(
            query=self.query,
            as_of_date=self.as_of_date,
            domains=self.domains,
            entity_id=self.entity_id,
            instrument_types=self.instrument_types,
            include_inactive=self.include_inactive,
            include_drafts=self.include_drafts,
            limit=self.limit,
        )


@dataclass(frozen=True)
class GetLawAsOfQuery:
    law_id: str
    as_of_date: Optional[date] = None


@dataclass(frozen=True)
class GetArticleAsOfQuery:
    law_id: str
    article_number: str
    as_of_date: Optional[date] = None


@dataclass(frozen=True)
class GetLawHistoryQuery:
    law_id: str


@dataclass(frozen=True)
class VerifyCitationQuery:
    citation: CitationRef
    as_of_date: Optional[date] = None


@dataclass(frozen=True)
class CheckCitationImpactsQuery:
    citations: tuple[CitationRef, ...]
    as_of_date: Optional[date] = None


@dataclass(frozen=True)
class ListChangesSinceQuery:
    since_seq: int = 0
    entity_id: Optional[str] = None
    limit: int = 100
