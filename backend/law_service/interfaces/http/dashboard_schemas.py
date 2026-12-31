"""Pydantic v2 response schemas for the National Law Dashboard REST endpoints."""
from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel

from law_service.application.dtos import (
    DashboardSummary,
    EntityOverview,
    LawCatalogEntry,
)
from law_service.domain import (
    ClearanceLevel,
    ConsumerPrincipal,
    InstrumentType,
    LawStatus,
    TextStatus,
)
from law_service.interfaces.http.schemas import LifecycleEventModel, RepealNoticeModel


class WhoAmIResponse(BaseModel):
    consumer_id: str
    tier: str
    entity_id: Optional[str] = None
    clearance: int
    clearance_name: str
    can_view_drafts: bool
    is_write_authority: bool
    allowed_domains: list[str]
    rate_limit_per_minute: int
    authenticated: bool

    @classmethod
    def from_principal(cls, principal: ConsumerPrincipal) -> "WhoAmIResponse":
        eff_clearance = principal.effective_clearance
        return cls(
            consumer_id=principal.consumer_id,
            tier=principal.tier.value,
            entity_id=principal.entity_id,
            clearance=int(eff_clearance),
            clearance_name=ClearanceLevel(int(eff_clearance)).name.lower(),
            can_view_drafts=principal.can_view_drafts,
            is_write_authority=principal.is_write_authority,
            allowed_domains=sorted(principal.allowed_domains),
            rate_limit_per_minute=principal.rate_limit_per_minute,
            authenticated=principal.consumer_id != "anonymous-public",
        )


class LawCatalogEntryModel(BaseModel):
    law_id: str
    law_number: str
    title_ar: str
    title_en: Optional[str] = None
    year: int
    instrument_type: InstrumentType
    authority_rank: int
    issuing_authority: str
    current_status: LawStatus
    status_as_of: LawStatus
    effective_from: date
    effective_to: Optional[date] = None
    superseded_by_law_id: Optional[str] = None
    domains: list[str]
    implementing_entities: list[str]
    clearance_level: int
    version: int
    article_count: int
    active_article_count: int
    repeal_notice: Optional[RepealNoticeModel] = None
    text_status: TextStatus = TextStatus.FULL_SPLIT

    @classmethod
    def from_domain(cls, entry: LawCatalogEntry) -> "LawCatalogEntryModel":
        return cls(
            law_id=entry.law_id,
            law_number=entry.law_number,
            title_ar=entry.title_ar,
            title_en=entry.title_en,
            year=entry.year,
            instrument_type=entry.instrument_type,
            authority_rank=entry.authority_rank,
            issuing_authority=entry.issuing_authority,
            current_status=entry.current_status,
            status_as_of=entry.status_as_of,
            effective_from=entry.effective_from,
            effective_to=entry.effective_to,
            superseded_by_law_id=entry.superseded_by_law_id,
            domains=list(entry.domains),
            implementing_entities=list(entry.implementing_entities),
            clearance_level=entry.clearance_level,
            version=entry.version,
            article_count=entry.article_count,
            active_article_count=entry.active_article_count,
            repeal_notice=RepealNoticeModel.from_domain(entry.repeal_notice),
            text_status=entry.text_status,
        )


class LawCatalogResponse(BaseModel):
    as_of_date: date
    total: int
    limit: int
    offset: int
    items: list[LawCatalogEntryModel]


class EntityCountModel(BaseModel):
    entity_id: str
    law_count: int


class DashboardSummaryResponse(BaseModel):
    as_of_date: date
    total_laws: int
    by_current_status: dict[str, int]
    by_status_as_of: dict[str, int]
    by_instrument_type: dict[str, int]
    entities: list[EntityCountModel]
    total_article_versions: int
    ledger_tip_seq: int
    ledger_tip_hash: str
    chain_verified: bool
    chain_error: Optional[str] = None
    recent_events: list[LifecycleEventModel]

    @classmethod
    def from_domain(cls, summary: DashboardSummary) -> "DashboardSummaryResponse":
        return cls(
            as_of_date=summary.as_of_date,
            total_laws=summary.total_laws,
            by_current_status=dict(summary.by_current_status),
            by_status_as_of=dict(summary.by_status_as_of),
            by_instrument_type=dict(summary.by_instrument_type),
            entities=[
                EntityCountModel(entity_id=ent, law_count=cnt)
                for ent, cnt in summary.entities
            ],
            total_article_versions=summary.total_article_versions,
            ledger_tip_seq=summary.ledger_tip_seq,
            ledger_tip_hash=summary.ledger_tip_hash,
            chain_verified=summary.chain_verified,
            chain_error=summary.chain_error,
            recent_events=[
                LifecycleEventModel.from_domain(ev) for ev in summary.recent_events
            ],
        )


class EntityOverviewResponse(BaseModel):
    entity_id: str
    as_of_date: date
    laws: list[LawCatalogEntryModel]
    recent_events: list[LifecycleEventModel]
    event_counts: dict[str, int]

    @classmethod
    def from_domain(cls, overview: EntityOverview) -> "EntityOverviewResponse":
        return cls(
            entity_id=overview.entity_id,
            as_of_date=overview.as_of_date,
            laws=[LawCatalogEntryModel.from_domain(l) for l in overview.laws],
            recent_events=[
                LifecycleEventModel.from_domain(ev) for ev in overview.recent_events
            ],
            event_counts=dict(overview.event_counts),
        )


class DemoIdentityModel(BaseModel):
    consumer_id: str
    label: str
    tier: str
    entity_id: Optional[str] = None
    api_key: str
