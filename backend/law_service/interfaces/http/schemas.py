"""Pydantic v2 HTTP schemas and shared domain ↔ DTO serializers for the REST & MCP surfaces."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from law_service.application import (
    AmendArticleCommand,
    CommandReceipt,
    DraftArticleInput,
    EnactLawCommand,
    RepealArticleCommand,
    TransitionLawCommand,
)
from law_service.domain import (
    ArticleStatus,
    ArticleVersion,
    ChangeFeedPage,
    CitationRef,
    ClearanceLevel,
    ConsolidatedLawView,
    ImpactCheckResult,
    ImpactStatus,
    InstrumentType,
    LawAction,
    LawHistoryView,
    LawRelation,
    LawSearchHit,
    LawStatus,
    LifecycleEvent,
    LifecycleEventType,
    RelationType,
    RepealNotice,
    TextStatus,
)


# ── Shared Domain Models in JSON ─────────────────────────────────────────────


class ArticleVersionModel(BaseModel):
    law_id: str
    article_number: str
    version: int
    text_ar: str
    text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None
    status: ArticleStatus
    effective_from: date
    effective_to: Optional[date] = None
    enacted_by_law_id: str
    superseded_by_law_id: Optional[str] = None
    amendment_note: Optional[str] = None
    content_hash: str

    @classmethod
    def from_domain(cls, art: ArticleVersion) -> "ArticleVersionModel":
        return cls(
            law_id=art.law_id,
            article_number=art.article_number,
            version=art.version,
            text_ar=art.text_ar,
            text_en=art.text_en,
            title_ar=art.title_ar,
            title_en=art.title_en,
            status=art.status,
            effective_from=art.effective_range.effective_from,
            effective_to=art.effective_range.effective_to,
            enacted_by_law_id=art.enacted_by_law_id,
            superseded_by_law_id=art.superseded_by_law_id,
            amendment_note=art.amendment_note,
            content_hash=str(art.content_hash),
        )


class RepealNoticeModel(BaseModel):
    """The law is recorded as in force, but it may have been repealed. Not confirmed by the authority."""

    possible_repealing_law_ids: list[str]
    source_says_not_in_force: bool

    @classmethod
    def from_domain(cls, notice: Optional[RepealNotice]) -> Optional["RepealNoticeModel"]:
        if notice is None:
            return None
        return cls(
            possible_repealing_law_ids=list(notice.possible_repealing_law_ids),
            source_says_not_in_force=notice.source_says_not_in_force,
        )


class LawSearchHitModel(BaseModel):
    law_id: str
    law_number: str
    title_ar: str
    title_en: Optional[str] = None
    instrument_type: InstrumentType
    authority_rank: int
    status_as_of: LawStatus
    article_number: Optional[str] = None
    article_version: Optional[int] = None
    snippet_ar: str
    snippet_en: Optional[str] = None
    effective_from: date
    effective_to: Optional[date] = None
    score: float
    match_sources: list[str] = Field(default_factory=list)
    implementing_entities: list[str] = Field(default_factory=list)
    repeal_notice: Optional[RepealNoticeModel] = None
    text_status: TextStatus = TextStatus.FULL_SPLIT

    @classmethod
    def from_domain(cls, hit: LawSearchHit) -> "LawSearchHitModel":
        return cls(
            law_id=hit.law_id,
            law_number=hit.law_number,
            title_ar=hit.title_ar,
            title_en=hit.title_en,
            instrument_type=hit.instrument_type,
            authority_rank=hit.authority_rank,
            status_as_of=hit.status_as_of,
            article_number=hit.article_number,
            article_version=hit.article_version,
            snippet_ar=hit.snippet_ar,
            snippet_en=hit.snippet_en,
            effective_from=hit.effective_from,
            effective_to=hit.effective_to,
            score=hit.score,
            match_sources=list(hit.match_sources),
            implementing_entities=list(hit.implementing_entities),
            repeal_notice=RepealNoticeModel.from_domain(hit.repeal_notice),
            text_status=hit.text_status,
        )


class SearchLawsRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    as_of: Optional[date] = None
    domains: list[str] = Field(default_factory=list)
    sector: Optional[str] = None
    entity_id: Optional[str] = None
    instrument_types: list[InstrumentType] = Field(default_factory=list)
    include_inactive: bool = False
    include_drafts: bool = False
    limit: int = Field(default=10, ge=1, le=100)

    def normalized_domains(self) -> tuple[str, ...]:
        combined = list(self.domains)
        if self.sector and self.sector.strip():
            combined.append(self.sector.strip())
        return tuple(dict.fromkeys(d.strip().lower() for d in combined if d and d.strip()))


class SearchLawsResponse(BaseModel):
    query: str
    as_of_date: date
    count: int
    hits: list[LawSearchHitModel]


class ConsolidatedLawResponse(BaseModel):
    law_id: str
    law_number: str
    title_ar: str
    title_en: Optional[str] = None
    year: int
    instrument_type: InstrumentType
    authority_rank: int
    issuing_authority: str
    as_of_date: date
    status_as_of: LawStatus
    current_status: LawStatus
    effective_from: date
    effective_to: Optional[date] = None
    superseded_by_law_id: Optional[str] = None
    domains: list[str]
    implementing_entities: list[str]
    summary_ar: Optional[str] = None
    summary_en: Optional[str] = None
    articles: list[ArticleVersionModel]
    version: int
    repeal_notice: Optional[RepealNoticeModel] = None
    text_status: TextStatus = TextStatus.FULL_SPLIT

    @classmethod
    def from_domain(cls, view: ConsolidatedLawView) -> "ConsolidatedLawResponse":
        return cls(
            law_id=view.law_id,
            law_number=view.law_number,
            title_ar=view.title_ar,
            title_en=view.title_en,
            year=view.year,
            instrument_type=view.instrument_type,
            authority_rank=view.authority_rank,
            issuing_authority=view.issuing_authority,
            as_of_date=view.as_of_date,
            status_as_of=view.status_as_of,
            current_status=view.current_status,
            effective_from=view.effective_from,
            effective_to=view.effective_to,
            superseded_by_law_id=view.superseded_by_law_id,
            domains=list(view.domains),
            implementing_entities=list(view.implementing_entities),
            summary_ar=view.summary_ar,
            summary_en=view.summary_en,
            articles=[ArticleVersionModel.from_domain(a) for a in view.articles],
            version=view.version,
            repeal_notice=RepealNoticeModel.from_domain(view.repeal_notice),
            text_status=view.text_status,
        )


class LifecycleEventModel(BaseModel):
    seq: int
    event_id: str
    law_id: str
    event_type: LifecycleEventType
    occurred_at: datetime
    effective_date: date
    actor_id: str
    from_status: Optional[str] = None
    to_status: str
    acting_law_id: Optional[str] = None
    article_number: Optional[str] = None
    article_version: Optional[int] = None
    implementing_entities: list[str] = Field(default_factory=list)
    reason: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    event_hash: str

    @classmethod
    def from_domain(cls, ev: LifecycleEvent) -> "LifecycleEventModel":
        return cls(
            seq=ev.seq,
            event_id=ev.event_id,
            law_id=ev.law_id,
            event_type=ev.event_type,
            occurred_at=ev.occurred_at,
            effective_date=ev.effective_date,
            actor_id=ev.actor_id,
            from_status=ev.from_status,
            to_status=ev.to_status,
            acting_law_id=ev.acting_law_id,
            article_number=ev.article_number,
            article_version=ev.article_version,
            implementing_entities=list(ev.implementing_entities),
            reason=ev.reason,
            metadata=dict(ev.metadata),
            prev_hash=ev.prev_hash,
            event_hash=ev.event_hash,
        )


class LawRelationModel(BaseModel):
    source_law_id: str
    target_law_id: str
    relation_type: RelationType
    effective_date: date
    target_articles: list[str] = Field(default_factory=list)
    note: str = ""

    @classmethod
    def from_domain(cls, rel: LawRelation) -> "LawRelationModel":
        return cls(
            source_law_id=rel.source_law_id,
            target_law_id=rel.target_law_id,
            relation_type=rel.relation_type,
            effective_date=rel.effective_date,
            target_articles=list(rel.target_articles),
            note=rel.note,
        )


class LawHistoryResponse(BaseModel):
    law_id: str
    law_number: str
    current_status: LawStatus
    chain_verified: bool
    events: list[LifecycleEventModel]
    relations: list[LawRelationModel]

    @classmethod
    def from_domain(cls, hist: LawHistoryView) -> "LawHistoryResponse":
        return cls(
            law_id=hist.law_id,
            law_number=hist.law_number,
            current_status=hist.current_status,
            chain_verified=hist.chain_verified,
            events=[LifecycleEventModel.from_domain(e) for e in hist.events],
            relations=[LawRelationModel.from_domain(r) for r in hist.relations],
        )


class CitationRefModel(BaseModel):
    law_id: str
    article_number: Optional[str] = None
    pinned_version: Optional[int] = Field(default=None, ge=1)
    relation: str = "IMPLEMENTS"

    def to_domain(self) -> CitationRef:
        return CitationRef(
            law_id=self.law_id,
            article_number=self.article_number,
            pinned_version=self.pinned_version,
            relation=self.relation,
        )


class VerifyCitationRequest(BaseModel):
    citation: CitationRefModel
    as_of: Optional[date] = None


class CheckImpactsRequest(BaseModel):
    citations: list[CitationRefModel] = Field(..., min_length=1, max_length=500)
    as_of: Optional[date] = None


class ImpactCheckResultModel(BaseModel):
    citation: CitationRefModel
    status: ImpactStatus
    needs_legal_review: bool
    as_of_date: date
    current_law_status: Optional[LawStatus] = None
    current_article_status: Optional[ArticleStatus] = None
    current_article_version: Optional[int] = None
    affecting_law_id: Optional[str] = None
    effective_change_date: Optional[date] = None
    detail: str = ""
    repeal_notice: Optional[RepealNoticeModel] = None

    @classmethod
    def from_domain(cls, res: ImpactCheckResult) -> "ImpactCheckResultModel":
        return cls(
            citation=CitationRefModel(
                law_id=res.citation.law_id,
                article_number=res.citation.article_number,
                pinned_version=res.citation.pinned_version,
                relation=res.citation.relation,
            ),
            status=res.status,
            needs_legal_review=res.needs_legal_review,
            as_of_date=res.as_of_date,
            current_law_status=res.current_law_status,
            current_article_status=res.current_article_status,
            current_article_version=res.current_article_version,
            affecting_law_id=res.affecting_law_id,
            effective_change_date=res.effective_change_date,
            detail=res.detail,
            repeal_notice=RepealNoticeModel.from_domain(res.repeal_notice),
        )


class CheckImpactsResponse(BaseModel):
    as_of_date: date
    needs_review_count: int
    results: list[ImpactCheckResultModel]


class ChangeFeedResponse(BaseModel):
    events: list[LifecycleEventModel]
    next_seq: int
    ledger_tip_seq: int
    ledger_tip_hash: str

    @classmethod
    def from_domain(cls, page: ChangeFeedPage) -> "ChangeFeedResponse":
        return cls(
            events=[LifecycleEventModel.from_domain(e) for e in page.events],
            next_seq=page.next_seq,
            ledger_tip_seq=page.ledger_tip_seq,
            ledger_tip_hash=page.ledger_tip_hash,
        )


class LatestReleaseResponse(BaseModel):
    release_id: Optional[str] = None
    schema_version: Optional[str] = None
    ledger_tip_seq: int
    ledger_tip_hash: str
    manifest_sha256: Optional[str] = None
    signature_ed25519: Optional[str] = None
    signer_key_id: Optional[str] = None
    created_at: Optional[datetime] = None


# ── Central Authority Write Plane Schemas ────────────────────────────────────


class DraftArticleRequest(BaseModel):
    article_number: str
    text_ar: str
    text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None

    def to_domain(self) -> DraftArticleInput:
        return DraftArticleInput(
            article_number=self.article_number,
            text_ar=self.text_ar,
            text_en=self.text_en,
            title_ar=self.title_ar,
            title_en=self.title_en,
        )


class EnactLawRequest(BaseModel):
    law_id: str
    law_number: str
    title_ar: str
    year: int = Field(..., ge=1900, le=2100)
    instrument_type: InstrumentType
    issuing_authority: str
    effective_from: date
    initial_status: LawStatus = LawStatus.ACTIVE
    title_en: Optional[str] = None
    articles: list[DraftArticleRequest] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=lambda: ["general"])
    implementing_entities: list[str] = Field(default_factory=list)
    clearance_level: ClearanceLevel = ClearanceLevel.PUBLIC
    summary_ar: Optional[str] = None
    summary_en: Optional[str] = None
    keywords: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    supersedes_law_id: Optional[str] = None
    reason: str = "Official Gazette publication"

    def to_command(self) -> EnactLawCommand:
        return EnactLawCommand(
            law_id=self.law_id,
            law_number=self.law_number,
            title_ar=self.title_ar,
            year=self.year,
            instrument_type=self.instrument_type,
            issuing_authority=self.issuing_authority,
            effective_from=self.effective_from,
            initial_status=self.initial_status,
            title_en=self.title_en,
            articles=tuple(a.to_domain() for a in self.articles),
            domains=tuple(self.domains),
            implementing_entities=tuple(self.implementing_entities),
            clearance_level=self.clearance_level,
            summary_ar=self.summary_ar,
            summary_en=self.summary_en,
            keywords=tuple(self.keywords),
            aliases=tuple(self.aliases),
            supersedes_law_id=self.supersedes_law_id,
            reason=self.reason,
        )


class TransitionLawRequest(BaseModel):
    action: LawAction
    effective_date: date
    acting_law_id: Optional[str] = None
    acting_instrument: Optional[InstrumentType] = None
    effective_to: Optional[date] = None
    reason: str = ""

    def to_command(self, law_id: str) -> TransitionLawCommand:
        return TransitionLawCommand(
            target_law_id=law_id,
            action=self.action,
            effective_date=self.effective_date,
            acting_law_id=self.acting_law_id,
            acting_instrument=self.acting_instrument,
            effective_to=self.effective_to,
            reason=self.reason,
        )


class AmendArticleRequest(BaseModel):
    new_text_ar: str
    amending_law_id: str
    amending_instrument: InstrumentType
    effective_date: date
    new_text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None
    amendment_note: Optional[str] = None

    def to_command(self, law_id: str, article_number: str) -> AmendArticleCommand:
        return AmendArticleCommand(
            target_law_id=law_id,
            article_number=article_number,
            new_text_ar=self.new_text_ar,
            amending_law_id=self.amending_law_id,
            amending_instrument=self.amending_instrument,
            effective_date=self.effective_date,
            new_text_en=self.new_text_en,
            title_ar=self.title_ar,
            title_en=self.title_en,
            amendment_note=self.amendment_note,
        )


class RepealArticleRequest(BaseModel):
    repealing_law_id: str
    repealing_instrument: InstrumentType
    effective_date: date
    reason: str = ""

    def to_command(self, law_id: str, article_number: str) -> RepealArticleCommand:
        return RepealArticleCommand(
            target_law_id=law_id,
            article_number=article_number,
            repealing_law_id=self.repealing_law_id,
            repealing_instrument=self.repealing_instrument,
            effective_date=self.effective_date,
            reason=self.reason,
        )


class CommandReceiptResponse(BaseModel):
    law_id: str
    status: LawStatus
    aggregate_version: int
    effective_date: date
    ledger_tip_seq: int
    ledger_tip_hash: str
    affected_article_number: Optional[str] = None
    affected_article_version: Optional[int] = None

    @classmethod
    def from_domain(cls, receipt: CommandReceipt) -> "CommandReceiptResponse":
        return cls(
            law_id=receipt.law_id,
            status=receipt.status,
            aggregate_version=receipt.aggregate_version,
            effective_date=receipt.effective_date,
            ledger_tip_seq=receipt.ledger_tip_seq,
            ledger_tip_hash=receipt.ledger_tip_hash,
            affected_article_number=receipt.affected_article_number,
            affected_article_version=receipt.affected_article_version,
        )
