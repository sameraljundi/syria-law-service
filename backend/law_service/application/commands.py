"""Write-plane command objects (restricted exclusively to `CENTRAL_AUTHORITY`)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional

from law_service.application.dtos import DraftArticleInput
from law_service.domain import ClearanceLevel, InstrumentType, LawAction, LawStatus


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class EnactLawCommand:
    """Register a new Parliamentary Law, Legislative Decree, Presidential Decree, or National Regulation."""

    law_id: str
    law_number: str
    title_ar: str
    year: int
    instrument_type: InstrumentType
    issuing_authority: str
    effective_from: date
    effective_to: Optional[date] = None
    initial_status: LawStatus = LawStatus.ACTIVE
    title_en: Optional[str] = None
    articles: tuple[DraftArticleInput, ...] = ()
    domains: tuple[str, ...] = ("general",)
    implementing_entities: tuple[str, ...] = ()
    clearance_level: ClearanceLevel = ClearanceLevel.PUBLIC
    summary_ar: Optional[str] = None
    summary_en: Optional[str] = None
    keywords: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    supersedes_law_id: Optional[str] = None
    reason: str = "Official Gazette publication"
    occurred_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True)
class AmendArticleCommand:
    """Amend an existing article (closing prior version at `effective_date`) or insert a new article."""

    target_law_id: str
    article_number: str
    new_text_ar: str
    amending_law_id: str
    amending_instrument: InstrumentType
    effective_date: date
    new_text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None
    amendment_note: Optional[str] = None
    occurred_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True)
class RepealArticleCommand:
    """Repeal a single article of an active Law without replacing its text."""

    target_law_id: str
    article_number: str
    repealing_law_id: str
    repealing_instrument: InstrumentType
    effective_date: date
    reason: str = ""
    occurred_at: datetime = field(default_factory=_utc_now)


@dataclass(frozen=True)
class TransitionLawCommand:
    """Execute a whole-law lifecycle transition (`SCHEDULE`, `ACTIVATE`, `SUSPEND`, `RESUME`, `CANCEL`, `REPLACE`)."""

    target_law_id: str
    action: LawAction
    effective_date: date
    acting_law_id: Optional[str] = None
    acting_instrument: Optional[InstrumentType] = None
    effective_to: Optional[date] = None
    reason: str = ""
    occurred_at: datetime = field(default_factory=_utc_now)
