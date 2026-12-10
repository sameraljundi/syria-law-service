"""Anti-Corruption Layer (ACL) bridging `backend/orchestrator` to `NationalLawPort` (Module A).

Keeps the orchestrator / Sovereign LLM Runtime strictly read-only and decoupled from
Module A's internal persistence or transport (HTTP API vs Air-Gapped Signed Snapshot).
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any, Optional, Sequence

from law_service.domain import (
    ArticleVersion,
    ChangeFeedPage,
    CitationRef,
    ClearanceLevel,
    ConsolidatedLawView,
    ConsumerPrincipal,
    ConsumerTier,
    ImpactCheckResult,
    LawHistoryView,
    LawSearchFilter,
    LawSearchHit,
    NationalLawPort,
)
from law_service.sdk import (
    ComposedLegalContext,
    EntityDecreePort,
    NormPrecedenceComposer,
    create_law_client,
)


def principal_from_orchestrator_metadata(
    metadata: Optional[dict[str, Any]] = None,
) -> ConsumerPrincipal:
    """Translate legacy orchestrator request metadata into a strict `ConsumerPrincipal`."""
    meta = metadata or {}
    raw_tier = str(meta.get("consumer_tier") or "private").strip().lower()
    tier = (
        ConsumerTier(raw_tier)
        if raw_tier in {t.value for t in ConsumerTier}
        else ConsumerTier.PRIVATE
    )
    # Never allow orchestrator runtime to claim CENTRAL_AUTHORITY write privilege
    if tier == ConsumerTier.CENTRAL_AUTHORITY:
        tier = ConsumerTier.GOV_MINISTRY

    clearance_map = {
        ConsumerTier.GOV_MINISTRY: ClearanceLevel.GOV_INTERNAL,
        ConsumerTier.SEMI_GOV: ClearanceLevel.SEMI_GOV_RESTRICTED,
        ConsumerTier.PRIVATE: ClearanceLevel.PUBLIC,
    }
    raw_domains = meta.get("allowed_domains") or ()
    return ConsumerPrincipal(
        consumer_id=str(meta.get("tenant_id") or meta.get("consumer_id") or "orchestrator-runtime"),
        tier=tier,
        entity_id=meta.get("entity_id"),
        clearance=clearance_map.get(tier, ClearanceLevel.PUBLIC),
        allowed_domains=frozenset(str(d) for d in raw_domains if d),
        can_view_drafts=False,
    )


class NationalLawServiceACL:
    """Read-only Anti-Corruption Layer consumed by `backend/orchestrator`."""

    def __init__(
        self,
        law_port: NationalLawPort,
        *,
        entity_port: Optional[EntityDecreePort] = None,
    ) -> None:
        self._port = law_port
        self._composer = NormPrecedenceComposer(law_port, entity_port)

    @classmethod
    def from_env(
        cls,
        *,
        entity_port: Optional[EntityDecreePort] = None,
    ) -> "NationalLawServiceACL":
        mode = os.getenv("LAW_SERVICE_MODE", "http").strip().lower()
        client = create_law_client(
            mode=mode,
            base_url=os.getenv("LAW_SERVICE_API_URL", "http://localhost:8015"),
            api_key=os.getenv("LAW_SERVICE_API_KEY"),
            snapshot_dir=Path(os.getenv("LAW_SERVICE_SNAPSHOT_DIR", "data/law_snapshot")),
            public_key_path=os.getenv("LAW_SERVICE_PUBLIC_KEY_PATH"),
        )
        return cls(client, entity_port=entity_port)

    def search_rag_hits(
        self,
        query: str,
        *,
        as_of_date: Optional[date] = None,
        domains: Sequence[str] = (),
        entity_id: Optional[str] = None,
        limit: int = 10,
        metadata: Optional[dict[str, Any]] = None,
    ) -> list[dict[str, Any]]:
        """Execute temporal-first search and project into orchestrator-compatible RAG hit dicts."""
        principal = principal_from_orchestrator_metadata(metadata)
        hits: list[LawSearchHit] = self._port.search_laws(
            LawSearchFilter(
                query=query,
                as_of_date=as_of_date or date.today(),
                domains=tuple(domains),
                entity_id=entity_id,
                limit=limit,
            ),
            principal=principal,
        )
        return [
            {
                "id": f"{h.law_id}:{h.article_number or 'overview'}:v{h.article_version or 1}",
                "score": h.score,
                "collection": "sovereign_legal_nodes",
                "payload": {
                    "document_id": h.law_id,
                    "law_number": h.law_number,
                    "title_ar": h.title_ar,
                    "title_en": h.title_en,
                    "instrument_type": h.instrument_type.value,
                    "authority_rank": h.authority_rank,
                    "status": h.status_as_of.value,
                    "article_number": h.article_number,
                    "version": h.article_version,
                    "text_arabic": h.snippet_ar,
                    "text_english": h.snippet_en,
                    "effective_from": h.effective_from.isoformat(),
                    "effective_to": h.effective_to.isoformat() if h.effective_to else None,
                    "implementing_entities": list(h.implementing_entities),
                    "match_sources": list(h.match_sources),
                },
            }
            for h in hits
        ]

    def get_law_as_of(
        self,
        law_id: str,
        *,
        as_of_date: Optional[date] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[ConsolidatedLawView]:
        return self._port.get_law_as_of(
            law_id,
            as_of_date=as_of_date,
            principal=principal_from_orchestrator_metadata(metadata),
        )

    def get_article_as_of(
        self,
        law_id: str,
        article_number: str,
        *,
        as_of_date: Optional[date] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[ArticleVersion]:
        return self._port.get_article_as_of(
            law_id,
            article_number,
            as_of_date=as_of_date,
            principal=principal_from_orchestrator_metadata(metadata),
        )

    def get_law_history(
        self,
        law_id: str,
        *,
        metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[LawHistoryView]:
        return self._port.get_law_history(
            law_id,
            principal=principal_from_orchestrator_metadata(metadata),
        )

    def check_citation_impacts(
        self,
        refs: Sequence[CitationRef],
        *,
        as_of_date: Optional[date] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> list[ImpactCheckResult]:
        return self._port.check_citation_impacts(
            refs,
            as_of_date=as_of_date,
            principal=principal_from_orchestrator_metadata(metadata),
        )

    def list_changes_since(
        self,
        since_seq: int = 0,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
        metadata: Optional[dict[str, Any]] = None,
    ) -> ChangeFeedPage:
        return self._port.list_changes_since(
            since_seq,
            entity_id=entity_id,
            limit=limit,
            principal=principal_from_orchestrator_metadata(metadata),
        )

    def compose_norm_context(
        self,
        query: str,
        *,
        as_of_date: Optional[date] = None,
        entity_id: Optional[str] = None,
        domains: tuple[str, ...] = (),
        metadata: Optional[dict[str, Any]] = None,
    ) -> ComposedLegalContext:
        return self._composer.compose(
            query,
            as_of_date=as_of_date,
            entity_id=entity_id,
            domains=domains,
            principal=principal_from_orchestrator_metadata(metadata),
        )
