"""Read-only dashboard query service for catalog exploration, KPIs, and entity monitoring."""
from __future__ import annotations

import threading
from collections import Counter
from datetime import date
from typing import Callable, Optional

from law_service.application.dtos import (
    DashboardSummary,
    EntityOverview,
    LawCatalogEntry,
)
from law_service.application.repeal_notice import RepealNoticeBuilder
from law_service.domain import (
    DEFAULT_PUBLIC_PRINCIPAL,
    GENESIS_HASH,
    AuditChainTamperError,
    ConsumerAccessPolicy,
    ConsumerPrincipal,
    InstrumentType,
    Law,
    LawStatus,
    LifecycleEvent,
    UnitOfWorkPort,
    verify_event_chain,
    verify_law_content_against_events,
)


def _to_catalog_entry(law: Law, as_of: date, notices: RepealNoticeBuilder) -> LawCatalogEntry:
    all_versions = law.all_article_versions()
    distinct_articles = len({art.article_number for art in all_versions})
    active_articles = len(law.consolidated_articles_as_of(as_of))
    return LawCatalogEntry(
        law_id=law.id.value,
        law_number=law.law_number,
        title_ar=law.title_ar,
        title_en=law.title_en,
        year=law.year,
        instrument_type=law.instrument_type,
        authority_rank=int(law.authority_rank or law.instrument_type.authority_rank),
        issuing_authority=law.issuing_authority,
        current_status=law.status,
        status_as_of=law.status_as_of(as_of),
        effective_from=law.effective_range.effective_from,
        effective_to=law.effective_range.effective_to,
        superseded_by_law_id=law.superseded_by_law_id,
        domains=law.domains,
        implementing_entities=law.implementing_entities,
        clearance_level=int(law.clearance_level),
        version=law.version,
        article_count=distinct_articles,
        active_article_count=active_articles,
        repeal_notice=notices.for_law(law, as_of),
        text_status=law.text_status,
    )


def _matches_query(law: Law, q_norm: str) -> bool:
    haystacks = [
        law.id.value,
        law.law_number,
        law.title_ar,
        law.title_en or "",
        *law.aliases,
    ]
    return any(q_norm in h.casefold() for h in haystacks if h)


class DashboardQueryService:
    """Read-only aggregation and catalog queries powering the National Law Dashboard."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        *,
        cache_laws: bool = False,
    ) -> None:
        """`cache_laws` keeps the loaded laws in memory until the audit ledger tip moves."""
        self._uow_factory = uow_factory
        self._cache_laws = cache_laws
        self._cache_lock = threading.Lock()
        self._cached_tip: Optional[tuple[int, str]] = None
        self._cached_laws: tuple[Law, ...] = ()

    def _load_laws(
        self,
        uow: UnitOfWorkPort,
        *,
        domain: Optional[str] = None,
        entity_id: Optional[str] = None,
        include_drafts: bool = False,
    ) -> list[Law]:
        if not self._cache_laws:
            return uow.laws.list_laws(
                domain=domain,
                entity_id=entity_id,
                include_drafts=include_drafts,
                limit=100_000,
                offset=0,
            )

        # Every lifecycle change appends a ledger event, so an unchanged tip means unchanged laws.
        # The lock makes simultaneous first requests share one load instead of each doing their own.
        with self._cache_lock:
            tip = uow.ledger.get_tip()
            if self._cached_tip != tip:
                self._cached_laws = tuple(
                    uow.laws.list_laws(include_drafts=True, limit=100_000, offset=0)
                )
                self._cached_tip = tip
            laws = self._cached_laws

        return [
            law
            for law in laws
            if (include_drafts or law.status != LawStatus.DRAFT)
            and (not domain or domain in law.domains)
            and (not entity_id or entity_id in law.implementing_entities)
        ]

    @staticmethod
    def _allow_drafts(principal: ConsumerPrincipal, include_drafts: bool) -> bool:
        return bool(
            include_drafts
            and principal.is_write_authority
            and principal.can_view_drafts
        )

    @staticmethod
    def _sort_laws(laws: list[Law]) -> list[Law]:
        return sorted(
            laws,
            key=lambda l: (
                -int(l.authority_rank or l.instrument_type.authority_rank),
                -l.year,
                l.id.value,
            ),
        )

    def list_catalog(
        self,
        principal: Optional[ConsumerPrincipal] = None,
        *,
        as_of: Optional[date] = None,
        domain: Optional[str] = None,
        entity_id: Optional[str] = None,
        instrument_type: Optional[InstrumentType] = None,
        status: Optional[LawStatus] = None,
        q: Optional[str] = None,
        include_drafts: bool = False,
        limit: int = 200,
        offset: int = 0,
    ) -> tuple[list[LawCatalogEntry], int]:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        effective_as_of = as_of or date.today()
        allow_drafts = self._allow_drafts(caller, include_drafts)
        norm_domain = domain.strip().lower() if domain and domain.strip() else None
        norm_entity = entity_id.strip().lower() if entity_id and entity_id.strip() else None
        q_norm = q.strip().casefold() if q and q.strip() else None

        with self._uow_factory() as uow:
            raw_laws = self._load_laws(
                uow,
                domain=norm_domain,
                entity_id=norm_entity,
                include_drafts=allow_drafts,
            )

        filtered: list[Law] = []
        for law in raw_laws:
            if not ConsumerAccessPolicy.can_read_law(caller, law, include_drafts=allow_drafts):
                continue
            if instrument_type is not None and law.instrument_type != instrument_type:
                continue
            if status is not None and law.status_as_of(effective_as_of) != status:
                continue
            if q_norm is not None and not _matches_query(law, q_norm):
                continue
            filtered.append(law)

        ordered = self._sort_laws(filtered)
        total = len(ordered)
        safe_offset = max(0, int(offset))
        safe_limit = max(1, int(limit))
        page_laws = ordered[safe_offset : safe_offset + safe_limit]
        with self._uow_factory() as uow:
            notices = RepealNoticeBuilder(uow, caller)
            entries = [_to_catalog_entry(law, effective_as_of, notices) for law in page_laws]
        return (entries, total)

    def summary(
        self,
        principal: Optional[ConsumerPrincipal] = None,
        *,
        as_of: Optional[date] = None,
        recent_limit: int = 25,
    ) -> DashboardSummary:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        effective_as_of = as_of or date.today()
        allow_drafts = self._allow_drafts(caller, include_drafts=True)

        with self._uow_factory() as uow:
            chain_verified = True
            chain_error: Optional[str] = None
            raw_laws: list[Law] = []
            try:
                raw_laws = self._load_laws(
                    uow,
                    include_drafts=allow_drafts,
                )
            except Exception as exc:
                if "content_hash mismatch" in str(exc):
                    chain_verified = False
                    chain_error = str(exc)
                else:
                    raise

            visible_laws = [
                law
                for law in raw_laws
                if ConsumerAccessPolicy.can_read_law(caller, law, include_drafts=allow_drafts)
            ]

            tip_seq, tip_hash = uow.ledger.get_tip()
            all_events: list[LifecycleEvent] = []

            if tip_seq > 0:
                all_events = uow.ledger.list_events_since(0, limit=tip_seq)
                if chain_verified:
                    try:
                        verify_event_chain(
                            all_events,
                            expected_start_seq=1,
                            expected_start_prev_hash=GENESIS_HASH,
                        )
                        events_by_law: dict[str, list[LifecycleEvent]] = {}
                        for ev in all_events:
                            events_by_law.setdefault(ev.law_id, []).append(ev)
                        live_hashes = uow.laws.read_verified_article_hashes()
                        for law_id, law_evs in events_by_law.items():
                            verify_law_content_against_events(
                                law_id, live_hashes.get(law_id, {}), law_evs
                            )
                    except AuditChainTamperError as exc:
                        chain_verified = False
                        chain_error = str(exc)

        by_current_status: Counter[str] = Counter()
        by_status_as_of: Counter[str] = Counter()
        by_instrument_type: Counter[str] = Counter()
        entity_counts: Counter[str] = Counter()
        total_article_versions = 0
        visible_ids: set[str] = set()

        for law in visible_laws:
            visible_ids.add(law.id.value)
            by_current_status[law.status.value] += 1
            by_status_as_of[law.status_as_of(effective_as_of).value] += 1
            by_instrument_type[law.instrument_type.value] += 1
            for ent in law.implementing_entities:
                entity_counts[ent] += 1
            total_article_versions += len(law.all_article_versions())

        sorted_entities = tuple(
            sorted(entity_counts.items(), key=lambda item: (-item[1], item[0]))
        )

        visible_events = [ev for ev in all_events if ev.law_id in visible_ids]
        visible_events.sort(key=lambda ev: ev.seq, reverse=True)
        capped_recent = tuple(visible_events[: max(1, int(recent_limit))])

        return DashboardSummary(
            as_of_date=effective_as_of,
            total_laws=len(visible_laws),
            by_current_status=dict(by_current_status),
            by_status_as_of=dict(by_status_as_of),
            by_instrument_type=dict(by_instrument_type),
            entities=sorted_entities,
            total_article_versions=total_article_versions,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
            chain_verified=chain_verified,
            chain_error=chain_error,
            recent_events=capped_recent,
        )

    def entity_overview(
        self,
        principal: Optional[ConsumerPrincipal],
        entity_id: str,
        *,
        as_of: Optional[date] = None,
        recent_limit: int = 50,
    ) -> EntityOverview:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        effective_as_of = as_of or date.today()
        norm_entity = entity_id.strip().lower()
        allow_drafts = self._allow_drafts(caller, include_drafts=True)

        with self._uow_factory() as uow:
            raw_laws = self._load_laws(
                uow,
                entity_id=norm_entity,
                include_drafts=allow_drafts,
            )
            visible_laws = self._sort_laws(
                [
                    law
                    for law in raw_laws
                    if ConsumerAccessPolicy.can_read_law(caller, law, include_drafts=allow_drafts)
                ]
            )
            visible_ids = {law.id.value for law in visible_laws}
            tip_seq, _ = uow.ledger.get_tip()
            raw_events = uow.ledger.list_events_since(
                0,
                entity_id=norm_entity,
                limit=max(1, tip_seq),
            )
            notices = RepealNoticeBuilder(uow, caller)
            catalog_entries = tuple(
                _to_catalog_entry(law, effective_as_of, notices) for law in visible_laws
            )

        visible_events = [ev for ev in raw_events if ev.law_id in visible_ids]
        event_counts: Counter[str] = Counter(ev.event_type.value for ev in visible_events)
        visible_events.sort(key=lambda ev: ev.seq, reverse=True)
        capped_recent = tuple(visible_events[: max(1, int(recent_limit))])

        return EntityOverview(
            entity_id=norm_entity,
            as_of_date=effective_as_of,
            laws=catalog_entries,
            recent_events=capped_recent,
            event_counts=dict(event_counts),
        )
