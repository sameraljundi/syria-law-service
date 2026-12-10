"""Application Use-Case Layer (CQRS-lite Command & Query Services for `national-law-service`)."""
from __future__ import annotations

from law_service.application.citation_impact_service import CitationImpactService
from law_service.application.commands import (
    AmendArticleCommand,
    EnactLawCommand,
    RepealArticleCommand,
    TransitionLawCommand,
)
from law_service.application.dtos import (
    CommandReceipt,
    DraftArticleInput,
)
from law_service.application.law_command_service import LawCommandService
from law_service.application.law_query_service import LawQueryService
from law_service.application.queries import (
    CheckCitationImpactsQuery,
    GetArticleAsOfQuery,
    GetLawAsOfQuery,
    GetLawHistoryQuery,
    ListChangesSinceQuery,
    SearchLawsQuery,
    VerifyCitationQuery,
)

__all__ = [
    "AmendArticleCommand",
    "CheckCitationImpactsQuery",
    "CitationImpactService",
    "CommandReceipt",
    "DraftArticleInput",
    "EnactLawCommand",
    "GetArticleAsOfQuery",
    "GetLawAsOfQuery",
    "GetLawHistoryQuery",
    "LawCommandService",
    "LawQueryService",
    "ListChangesSinceQuery",
    "RepealArticleCommand",
    "SearchLawsQuery",
    "TransitionLawCommand",
    "VerifyCitationQuery",
]
