"""Application-layer Data Transfer Objects (DTOs) for write receipts and read projections."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from law_service.domain import (
    ArticleVersion,
    ChangeFeedPage,
    ConsolidatedLawView,
    ImpactCheckResult,
    LawHistoryView,
    LawSearchFilter,
    LawSearchHit,
    LawStatus,
)


@dataclass(frozen=True)
class DraftArticleInput:
    """Input payload for registering an initial v1 article during Law creation."""

    article_number: str
    text_ar: str
    text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None


@dataclass(frozen=True)
class CommandReceipt:
    """Authoritative receipt returned after a Central Legal Authority mutation commits."""

    law_id: str
    status: LawStatus
    aggregate_version: int
    effective_date: date
    ledger_tip_seq: int
    ledger_tip_hash: str
    affected_article_number: Optional[str] = None
    affected_article_version: Optional[int] = None


__all__ = [
    "ArticleVersion",
    "ChangeFeedPage",
    "CommandReceipt",
    "ConsolidatedLawView",
    "DraftArticleInput",
    "ImpactCheckResult",
    "LawHistoryView",
    "LawSearchFilter",
    "LawSearchHit",
]
