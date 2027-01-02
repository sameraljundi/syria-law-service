"""Hexagonal Ports (Driving `NationalLawPort` & Driven Persistence/Search Contracts)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from types import TracebackType
from typing import Optional, Sequence, Type

from law_service.domain.events import LifecycleEvent
from law_service.domain.graph import LawRelation, LegislationGraph
from law_service.domain.models import ArticleVersion, Law
from law_service.domain.policies import ConsumerPrincipal
from law_service.domain.value_objects import (
    CitationRef,
    ImpactCheckResult,
    InstrumentType,
    LawStatus,
    RepealNotice,
    TextStatus,
)


# ── Canonical Read Projections (Shared by API, MCP, SDK, and Offline Snapshot) ──


@dataclass(frozen=True)
class LawSearchFilter:
    """Query specification for temporal-first legal search."""

    query: str
    as_of_date: Optional[date] = None
    domains: tuple[str, ...] = ()
    entity_id: Optional[str] = None
    instrument_types: tuple[InstrumentType, ...] = ()
    include_inactive: bool = False
    include_drafts: bool = False
    limit: int = 10


@dataclass(frozen=True)
class LawSearchHit:
    """Grounded, point-in-time search hit ranked by hybrid fusion + norm hierarchy."""

    law_id: str
    law_number: str
    title_ar: str
    title_en: Optional[str]
    instrument_type: InstrumentType
    authority_rank: int
    status_as_of: LawStatus
    article_number: Optional[str]
    article_version: Optional[int]
    snippet_ar: str
    snippet_en: Optional[str]
    effective_from: date
    effective_to: Optional[date]
    score: float
    match_sources: tuple[str, ...] = ()
    implementing_entities: tuple[str, ...] = ()
    repeal_notice: Optional[RepealNotice] = None
    text_status: TextStatus = TextStatus.FULL_SPLIT


@dataclass(frozen=True)
class ConsolidatedLawView:
    """Point-in-time consolidated projection of a Law and its active articles on `as_of_date`."""

    law_id: str
    law_number: str
    title_ar: str
    title_en: Optional[str]
    year: int
    instrument_type: InstrumentType
    authority_rank: int
    issuing_authority: str
    as_of_date: date
    status_as_of: LawStatus
    current_status: LawStatus
    effective_from: date
    effective_to: Optional[date]
    superseded_by_law_id: Optional[str]
    domains: tuple[str, ...]
    implementing_entities: tuple[str, ...]
    summary_ar: Optional[str]
    summary_en: Optional[str]
    articles: tuple[ArticleVersion, ...]
    version: int
    repeal_notice: Optional[RepealNotice] = None
    text_status: TextStatus = TextStatus.FULL_SPLIT


@dataclass(frozen=True)
class LawHistoryView:
    """Complete immutable lifecycle audit trail and legislative DAG lineage for a Law."""

    law_id: str
    law_number: str
    current_status: LawStatus
    events: tuple[LifecycleEvent, ...]
    relations: tuple[LawRelation, ...]
    chain_verified: bool


@dataclass(frozen=True)
class ChangeFeedPage:
    """Incremental change feed page for downstream Entity Modules (Module B) subscribing to updates."""

    events: tuple[LifecycleEvent, ...]
    next_seq: int
    ledger_tip_seq: int
    ledger_tip_hash: str


# ── Driving Port (Consumer Contract) ─────────────────────────────────────────


class NationalLawPort(ABC):
    """Universal read-only plug-in contract for any Gov, Semi-Gov, or Private AI system.

    Implemented identically by:
      1. `LawQueryService` (in-process application service)
      2. `HttpNationalLawAdapter` (connected REST API client)
      3. `SnapshotNationalLawAdapter` (air-gapped signed snapshot reader)
    """

    @abstractmethod
    def search_laws(
        self,
        search_filter: LawSearchFilter,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[LawSearchHit]:
        """Search national legislation with temporal `as_of_date` pre-filtering and norm-rank fusion."""

    @abstractmethod
    def get_law_as_of(
        self,
        law_id: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ConsolidatedLawView]:
        """Return consolidated law metadata and active articles as of `as_of_date` (default: today)."""

    @abstractmethod
    def get_article_as_of(
        self,
        law_id: str,
        article_number: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ArticleVersion]:
        """Return the exact `ArticleVersion` in force on `as_of_date`, or None."""

    @abstractmethod
    def get_law_history(
        self,
        law_id: str,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[LawHistoryView]:
        """Return full WORM lifecycle history and amendment/repeal relations for `law_id`."""

    @abstractmethod
    def verify_citation(
        self,
        ref: CitationRef,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ImpactCheckResult:
        """Verify whether a single legal citation is active, amended, suspended, or repealed on `as_of_date`."""

    @abstractmethod
    def check_citation_impacts(
        self,
        refs: Sequence[CitationRef],
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[ImpactCheckResult]:
        """Batch-evaluate Entity Admin Decree `legal_basis` anchors to flag cascade review needs."""

    @abstractmethod
    def list_changes_since(
        self,
        since_seq: int = 0,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ChangeFeedPage:
        """Stream ordered lifecycle events after `since_seq`, optionally filtered by `entity_id`."""


# ── Driven Ports (Infrastructure Adapters) ───────────────────────────────────


class LawRepositoryPort(ABC):
    """Persistence port for loading and saving `Law` aggregates and resolving aliases."""

    @abstractmethod
    def get_by_id(self, law_id: str) -> Optional[Law]:
        """Load complete `Law` aggregate (including all `ArticleVersion`s and suspensions) by canonical ID."""

    @abstractmethod
    def resolve_alias(self, alias_or_number: str) -> Optional[str]:
        """Resolve a normalized alias or law number string to a canonical `law_id`."""

    @abstractmethod
    def list_laws(
        self,
        *,
        domain: Optional[str] = None,
        entity_id: Optional[str] = None,
        include_drafts: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Law]:
        """List `Law` aggregates matching optional domain / implementing_entity filters."""

    @abstractmethod
    def save(self, law: Law) -> None:
        """Insert or update a `Law` aggregate and all its `ArticleVersion`s and aliases."""

    @abstractmethod
    def read_verified_article_hashes(
        self,
        law_id: Optional[str] = None,
    ) -> dict[str, dict[tuple[str, int], str]]:
        """Read live article rows from storage, verify each stored hash against its text, and return digests.

        Raises `AuditChainTamperError` immediately if any row's stored `content_hash`
        does not match the SHA-256 digest recomputed from `text_ar` / `text_en`.
        """


class RelationRepositoryPort(ABC):
    """Persistence port for directed legislative relationships (`LawRelation`)."""

    @abstractmethod
    def add_relation(self, relation: LawRelation) -> None:
        """Persist a validated directed `LawRelation`."""

    @abstractmethod
    def get_relations_for_law(self, law_id: str) -> list[LawRelation]:
        """Return all incoming and outgoing relations touching `law_id`."""

    @abstractmethod
    def load_graph(self) -> LegislationGraph:
        """Load the full `LegislationGraph` DAG for cycle validation and lineage walks."""


class AuditLedgerPort(ABC):
    """Append-only WORM persistence port for hash-chained `LifecycleEvent`s."""

    @abstractmethod
    def get_tip(self) -> tuple[int, str]:
        """Return `(last_seq, last_event_hash)` or `(0, GENESIS_HASH)` when ledger is empty."""

    @abstractmethod
    def append_event(self, event: LifecycleEvent) -> None:
        """Append a sequenced, hash-chained `LifecycleEvent` (UPDATE/DELETE forbidden)."""

    @abstractmethod
    def get_events_for_law(self, law_id: str) -> list[LifecycleEvent]:
        """Return all events for `law_id` ordered by `seq` ascending."""

    @abstractmethod
    def list_events_since(
        self,
        since_seq: int,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[LifecycleEvent]:
        """Return up to `limit` events with `seq > since_seq`, optionally filtered by `entity_id`."""


class UnitOfWorkPort(ABC):
    """Atomic transactional boundary coordinating Law, Relation, and WORM Audit Ledger writes."""

    laws: LawRepositoryPort
    relations: RelationRepositoryPort
    ledger: AuditLedgerPort

    @abstractmethod
    def __enter__(self) -> "UnitOfWorkPort":
        """Open transactional unit of work."""

    @abstractmethod
    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Rollback automatically on unhandled exception and release resources."""

    @abstractmethod
    def commit(self) -> None:
        """Commit all aggregate, relation, and ledger mutations atomically."""

    @abstractmethod
    def rollback(self) -> None:
        """Abort uncommitted changes in the current transaction."""


@dataclass(frozen=True)
class CandidateArticleScore:
    """Raw candidate hit from a lexical (BM25/FTS) or dense vector search adapter."""

    law_id: str
    article_number: str
    article_version: int
    score: float


class LexicalSearchPort(ABC):
    """Driven port for bilingual Arabic/English full-text lexical retrieval (PG-FTS / SQLite FTS5)."""

    @abstractmethod
    def search_articles(
        self,
        query: str,
        *,
        as_of_date: date,
        domains: tuple[str, ...] = (),
        entity_id: Optional[str] = None,
        include_inactive: bool = False,
        limit: int = 20,
    ) -> list[CandidateArticleScore]:
        """Return top lexical article candidates pre-filtered by `as_of_date`."""


class VectorSearchPort(ABC):
    """Driven port for dense semantic vector search (Qdrant HNSW / offline NumPy matrix)."""

    @abstractmethod
    def search_vectors(
        self,
        query_vector: Sequence[float],
        *,
        as_of_date: date,
        domains: tuple[str, ...] = (),
        entity_id: Optional[str] = None,
        include_inactive: bool = False,
        limit: int = 20,
    ) -> list[CandidateArticleScore]:
        """Return top dense vector article candidates pre-filtered by `as_of_date`."""


class EmbeddingPort(ABC):
    """Driven port for query text vectorization."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Generate embedding vector for `text`."""
