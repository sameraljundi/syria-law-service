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
    InstrumentType,
    LawHistoryView,
    LawSearchFilter,
    LawSearchHit,
    LawStatus,
    LifecycleEvent,
    RepealNotice,
    TextStatus,
)


@dataclass(frozen=True)
class DraftArticleInput:
    """Input payload for registering an initial v1 article during Law creation."""

    article_number: str
    text_ar: str
    text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None
    amendment_note: Optional[str] = None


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


@dataclass(frozen=True)
class LawCatalogEntry:
    """Summary projection of a Law/Decree for dashboard catalog & entity views."""

    law_id: str
    law_number: str
    title_ar: str
    title_en: Optional[str]
    year: int
    instrument_type: InstrumentType
    authority_rank: int
    issuing_authority: str
    current_status: LawStatus
    status_as_of: LawStatus
    effective_from: date
    effective_to: Optional[date]
    superseded_by_law_id: Optional[str]
    domains: tuple[str, ...]
    implementing_entities: tuple[str, ...]
    clearance_level: int
    version: int
    article_count: int
    active_article_count: int
    repeal_notice: Optional[RepealNotice] = None
    text_status: TextStatus = TextStatus.FULL_SPLIT


@dataclass(frozen=True)
class DashboardSummary:
    """System-wide dashboard KPIs, status/instrument breakdowns, entities, and WORM tip."""

    as_of_date: date
    total_laws: int
    by_current_status: dict[str, int]
    by_status_as_of: dict[str, int]
    by_instrument_type: dict[str, int]
    entities: tuple[tuple[str, int], ...]
    total_article_versions: int
    ledger_tip_seq: int
    ledger_tip_hash: str
    chain_verified: bool
    chain_error: Optional[str]
    recent_events: tuple[LifecycleEvent, ...]


@dataclass(frozen=True)
class EntityOverview:
    """Entity-scoped laws, recent lifecycle changes, and event counts."""

    entity_id: str
    as_of_date: date
    laws: tuple[LawCatalogEntry, ...]
    recent_events: tuple[LifecycleEvent, ...]
    event_counts: dict[str, int]


__all__ = [
    "ArticleVersion",
    "ChangeFeedPage",
    "CommandReceipt",
    "ConsolidatedLawView",
    "DashboardSummary",
    "DraftArticleInput",
    "EntityOverview",
    "ImpactCheckResult",
    "LawCatalogEntry",
    "LawHistoryView",
    "LawSearchFilter",
    "LawSearchHit",
]
