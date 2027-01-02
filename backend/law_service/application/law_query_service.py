"""Read-plane application service implementing `NationalLawPort` with temporal-first hybrid fusion."""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional, Sequence

from law_service.application.citation_impact_service import CitationImpactService
from law_service.application.repeal_notice import RepealNoticeBuilder
from law_service.domain import (
    DEFAULT_PUBLIC_PRINCIPAL,
    GENESIS_HASH,
    AmbiguousLawNameError,
    ArticleVersion,
    AuditChainTamperError,
    ChangeFeedPage,
    CitationRef,
    ConsolidatedLawView,
    ConsumerAccessPolicy,
    ConsumerPrincipal,
    EmbeddingPort,
    ImpactCheckResult,
    Law,
    LawHistoryView,
    LawRepositoryPort,
    LawSearchFilter,
    LawSearchHit,
    LawStatus,
    LexicalSearchPort,
    NationalLawPort,
    RepealNotice,
    UnitOfWorkPort,
    VectorSearchPort,
    verify_event_chain,
    verify_law_content_against_events,
)
from law_service.infrastructure.retrieval.alias_index import DatabaseAliasResolver, find_laws
from law_service.infrastructure.retrieval.fusion import (
    RankedLegItem,
    fuse_candidates_with_hierarchy,
)

_OVERVIEW_SENTINEL = "__OVERVIEW__"


class LawQueryService(NationalLawPort):
    """In-process read-only implementation of `NationalLawPort` across Gov, Semi-Gov, and Private callers."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        *,
        lexical_search: Optional[LexicalSearchPort] = None,
        vector_search: Optional[VectorSearchPort] = None,
        embedder: Optional[EmbeddingPort] = None,
        alias_resolver: Optional[DatabaseAliasResolver] = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._lexical = lexical_search
        self._vector = vector_search
        self._embedder = embedder
        self._alias_resolver = alias_resolver or DatabaseAliasResolver()
        self._impact_service = CitationImpactService(uow_factory)

    @staticmethod
    def _resolve_readable_law(
        law_id_or_name: str,
        repo: LawRepositoryPort,
        caller: ConsumerPrincipal,
        *,
        include_drafts: bool = False,
    ) -> Optional[Law]:
        """The one law the caller may read under this ID or name; None when there is none."""

        def _can_read(law: Law) -> bool:
            return ConsumerAccessPolicy.can_read_law(caller, law, include_drafts=include_drafts)

        by_id = repo.get_by_id(law_id_or_name)
        if by_id is not None:
            return by_id if _can_read(by_id) else None

        readable = [law for law in find_laws(law_id_or_name, repo) if _can_read(law)]
        if len(readable) > 1:
            law_ids = ", ".join(sorted(law.id.value for law in readable))
            raise AmbiguousLawNameError(
                f"'{law_id_or_name}' belongs to more than one law: {law_ids}. Use the full ID."
            )
        return readable[0] if readable else None

    @staticmethod
    def _build_consolidated_view(
        law: Law, as_of: date, repeal_notice: Optional[RepealNotice]
    ) -> ConsolidatedLawView:
        st_as_of = law.status_as_of(as_of)
        if st_as_of == LawStatus.DRAFT:
            articles = tuple(law.all_article_versions())
        else:
            articles = tuple(law.consolidated_articles_as_of(as_of))

        return ConsolidatedLawView(
            law_id=law.id.value,
            law_number=law.law_number,
            title_ar=law.title_ar,
            title_en=law.title_en,
            year=law.year,
            instrument_type=law.instrument_type,
            authority_rank=int(law.authority_rank or law.instrument_type.authority_rank),
            issuing_authority=law.issuing_authority,
            as_of_date=as_of,
            status_as_of=st_as_of,
            current_status=law.status,
            effective_from=law.effective_range.effective_from,
            effective_to=law.effective_range.effective_to,
            superseded_by_law_id=law.superseded_by_law_id,
            domains=law.domains,
            implementing_entities=law.implementing_entities,
            summary_ar=law.summary_ar,
            summary_en=law.summary_en,
            articles=articles,
            version=law.version,
            repeal_notice=repeal_notice,
            text_status=law.text_status,
        )

    def search_laws(
        self,
        search_filter: LawSearchFilter,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[LawSearchHit]:
        query = (search_filter.query or "").strip()
        if not query or search_filter.limit < 1:
            return []

        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        as_of = search_filter.as_of_date or date.today()
        allow_drafts = bool(
            search_filter.include_drafts
            and caller.is_write_authority
            and caller.can_view_drafts
        )
        domain_filter = {d.strip().lower() for d in search_filter.domains if d and d.strip()}
        entity_filter = search_filter.entity_id.strip().lower() if search_filter.entity_id else None
        inst_filter = set(search_filter.instrument_types)

        with self._uow_factory() as uow:
            law_cache: dict[str, Optional[Law]] = {}
            resolved_articles: dict[tuple[str, str, int], tuple[Law, Optional[ArticleVersion], LawStatus]] = {}

            def _load_eligible_law(law_id: str) -> Optional[tuple[Law, LawStatus]]:
                if law_id not in law_cache:
                    law_cache[law_id] = uow.laws.get_by_id(law_id)
                law = law_cache[law_id]
                if law is None:
                    return None
                if not ConsumerAccessPolicy.can_read_law(caller, law, include_drafts=allow_drafts):
                    return None
                if inst_filter and law.instrument_type not in inst_filter:
                    return None
                if domain_filter and not (set(law.domains) & domain_filter):
                    return None
                if entity_filter and entity_filter not in law.implementing_entities:
                    return None

                st_as_of = law.status_as_of(as_of)
                if st_as_of == LawStatus.DRAFT and not allow_drafts:
                    return None
                if not search_filter.include_inactive and st_as_of != LawStatus.DRAFT:
                    if not st_as_of.is_in_force:
                        return None
                return (law, st_as_of)

            def _register_article_candidate(
                law_id: str,
                article_number: Optional[str],
                preferred_version: Optional[int],
                raw_score: float,
            ) -> list[RankedLegItem]:
                loaded = _load_eligible_law(law_id)
                if loaded is None:
                    return []
                law, st_as_of = loaded
                auth_rank = int(law.authority_rank or law.instrument_type.authority_rank)

                # Whole-law match without a specific article designator
                if article_number is None:
                    active_arts = (
                        law.all_article_versions()
                        if st_as_of == LawStatus.DRAFT
                        else law.consolidated_articles_as_of(as_of)
                    )
                    if not active_arts and search_filter.include_inactive:
                        active_arts = law.all_article_versions()
                    if active_arts:
                        items: list[RankedLegItem] = []
                        for art in active_arts[:3]:
                            key = (law.id.value, art.article_number, art.version)
                            resolved_articles[key] = (law, art, st_as_of)
                            items.append(
                                RankedLegItem(
                                    law_id=law.id.value,
                                    article_number=art.article_number,
                                    article_version=art.version,
                                    authority_rank=auth_rank,
                                    raw_score=raw_score,
                                )
                            )
                        return items

                    key = (law.id.value, _OVERVIEW_SENTINEL, law.version)
                    resolved_articles[key] = (law, None, st_as_of)
                    return [
                        RankedLegItem(
                            law_id=law.id.value,
                            article_number=_OVERVIEW_SENTINEL,
                            article_version=law.version,
                            authority_rank=auth_rank,
                            raw_score=raw_score,
                        )
                    ]

                # Specific article match: verify temporal validity on `as_of`
                selected_art: Optional[ArticleVersion] = None
                if st_as_of == LawStatus.DRAFT and allow_drafts:
                    hist = law.article_history(article_number)
                    selected_art = hist[-1] if hist else None
                elif not search_filter.include_inactive:
                    selected_art = law.article_as_of(article_number, as_of)
                    if (
                        selected_art is not None
                        and preferred_version is not None
                        and selected_art.version != preferred_version
                    ):
                        # Stale superseded version surfaced by an index — reject!
                        return []
                else:
                    hist = law.article_history(article_number)
                    if preferred_version is not None:
                        selected_art = next((v for v in hist if v.version == preferred_version), None)
                    if selected_art is None and hist:
                        selected_art = law.article_as_of(article_number, as_of) or hist[-1]

                if selected_art is None:
                    return []

                key = (law.id.value, selected_art.article_number, selected_art.version)
                resolved_articles[key] = (law, selected_art, st_as_of)
                return [
                    RankedLegItem(
                        law_id=law.id.value,
                        article_number=selected_art.article_number,
                        article_version=selected_art.version,
                        authority_rank=auth_rank,
                        raw_score=raw_score,
                    )
                ]

            legs: dict[str, list[RankedLegItem]] = {"exact": [], "sparse": [], "dense": []}
            fetch_limit = max(20, search_filter.limit * 3)

            # Leg 1: Exact citation / DB alias fast-path
            for exact_ref in self._alias_resolver.resolve_from_query(query, uow.laws):
                legs["exact"].extend(
                    _register_article_candidate(
                        exact_ref.law_id,
                        exact_ref.article_number,
                        preferred_version=None,
                        raw_score=1.0,
                    )
                )

            # Leg 2: Sparse BM25 / FTS lexical search
            if self._lexical is not None:
                sparse_hits = self._lexical.search_articles(
                    query,
                    as_of_date=as_of,
                    domains=search_filter.domains,
                    entity_id=search_filter.entity_id,
                    include_inactive=search_filter.include_inactive,
                    limit=fetch_limit,
                )
                for cand in sparse_hits:
                    legs["sparse"].extend(
                        _register_article_candidate(
                            cand.law_id,
                            cand.article_number,
                            preferred_version=cand.article_version,
                            raw_score=cand.score,
                        )
                    )

            # Leg 3: Dense semantic vector search
            if self._vector is not None and self._embedder is not None:
                q_vec = self._embedder.embed_query(query)
                dense_hits = self._vector.search_vectors(
                    q_vec,
                    as_of_date=as_of,
                    domains=search_filter.domains,
                    entity_id=search_filter.entity_id,
                    include_inactive=search_filter.include_inactive,
                    limit=fetch_limit,
                )
                for cand in dense_hits:
                    legs["dense"].extend(
                        _register_article_candidate(
                            cand.law_id,
                            cand.article_number,
                            preferred_version=cand.article_version,
                            raw_score=cand.score,
                        )
                    )

            fused = fuse_candidates_with_hierarchy(legs)[: search_filter.limit]
            builder = RepealNoticeBuilder(uow, caller)
            notices: dict[str, Optional[RepealNotice]] = {}
            for item in fused:
                if item.law_id not in notices:
                    law = resolved_articles[(item.law_id, item.article_number, item.article_version)][0]
                    notices[item.law_id] = builder.for_law(law, as_of)

        hits: list[LawSearchHit] = []
        for item in fused:
            key = (item.law_id, item.article_number, item.article_version)
            law, art, st_as_of = resolved_articles[key]
            if art is None:
                hits.append(
                    LawSearchHit(
                        law_id=law.id.value,
                        law_number=law.law_number,
                        title_ar=law.title_ar,
                        title_en=law.title_en,
                        instrument_type=law.instrument_type,
                        authority_rank=item.authority_rank,
                        status_as_of=st_as_of,
                        article_number=None,
                        article_version=None,
                        snippet_ar=law.summary_ar or law.title_ar,
                        snippet_en=law.summary_en or law.title_en,
                        effective_from=law.effective_range.effective_from,
                        effective_to=law.effective_range.effective_to,
                        score=item.fused_score,
                        match_sources=item.match_sources,
                        implementing_entities=law.implementing_entities,
                        repeal_notice=notices[item.law_id],
                        text_status=law.text_status,
                    )
                )
            else:
                hits.append(
                    LawSearchHit(
                        law_id=law.id.value,
                        law_number=law.law_number,
                        title_ar=law.title_ar,
                        title_en=law.title_en,
                        instrument_type=law.instrument_type,
                        authority_rank=item.authority_rank,
                        status_as_of=st_as_of,
                        article_number=art.article_number,
                        article_version=art.version,
                        snippet_ar=art.text_ar,
                        snippet_en=art.text_en,
                        effective_from=art.effective_range.effective_from,
                        effective_to=art.effective_range.effective_to,
                        score=item.fused_score,
                        match_sources=item.match_sources,
                        implementing_entities=law.implementing_entities,
                        repeal_notice=notices[item.law_id],
                        text_status=law.text_status,
                    )
                )
        return hits

    def get_law_as_of(
        self,
        law_id: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ConsolidatedLawView]:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        as_of = as_of_date or date.today()
        allow_drafts = bool(caller.is_write_authority and caller.can_view_drafts)

        with self._uow_factory() as uow:
            law = self._resolve_readable_law(
                law_id, uow.laws, caller, include_drafts=allow_drafts
            )
            if law is None:
                return None
            return self._build_consolidated_view(
                law, as_of, RepealNoticeBuilder(uow, caller).for_law(law, as_of)
            )

    def get_article_as_of(
        self,
        law_id: str,
        article_number: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ArticleVersion]:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        as_of = as_of_date or date.today()

        with self._uow_factory() as uow:
            law = self._resolve_readable_law(law_id, uow.laws, caller)
            if law is None:
                return None
            return law.article_as_of(article_number, as_of)

    def get_law_history(
        self,
        law_id: str,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[LawHistoryView]:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        allow_drafts = bool(caller.is_write_authority and caller.can_view_drafts)

        with self._uow_factory() as uow:
            try:
                law = self._resolve_readable_law(
                    law_id, uow.laws, caller, include_drafts=allow_drafts
                )
            except Exception as exc:
                if "content_hash mismatch" not in str(exc):
                    raise
                law_events = uow.ledger.get_events_for_law(law_id)
                relations = uow.relations.get_relations_for_law(law_id)
                return LawHistoryView(
                    law_id=law_id,
                    law_number=law_id,
                    current_status=LawStatus.ACTIVE,
                    events=tuple(law_events),
                    relations=tuple(relations),
                    chain_verified=False,
                )
            if law is None:
                return None

            law_events = uow.ledger.get_events_for_law(law.id.value)
            relations = uow.relations.get_relations_for_law(law.id.value)

            # Verify cryptographic integrity of the global WORM hash chain up to this law's latest event
            # and confirm persisted article wording matches the hashes committed in the ledger.
            chain_ok = True
            if law_events:
                max_seq = law_events[-1].seq
                global_slice = uow.ledger.list_events_since(0, limit=max_seq)
                try:
                    verify_event_chain(
                        global_slice,
                        expected_start_seq=1,
                        expected_start_prev_hash=GENESIS_HASH,
                    )
                    live_hashes = uow.laws.read_verified_article_hashes(law.id.value)
                    verify_law_content_against_events(
                        law.id.value, live_hashes.get(law.id.value, {}), law_events
                    )
                except AuditChainTamperError:
                    chain_ok = False

            return LawHistoryView(
                law_id=law.id.value,
                law_number=law.law_number,
                current_status=law.status,
                events=tuple(law_events),
                relations=tuple(relations),
                chain_verified=chain_ok,
            )

    def verify_citation(
        self,
        ref: CitationRef,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ImpactCheckResult:
        return self._impact_service.verify_citation(
            ref,
            as_of_date=as_of_date,
            principal=principal,
        )

    def check_citation_impacts(
        self,
        refs: Sequence[CitationRef],
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[ImpactCheckResult]:
        return self._impact_service.check_citation_impacts(
            refs,
            as_of_date=as_of_date,
            principal=principal,
        )

    def list_changes_since(
        self,
        since_seq: int = 0,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ChangeFeedPage:
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL
        allow_drafts = bool(caller.is_write_authority and caller.can_view_drafts)
        safe_since = max(0, int(since_seq))
        safe_limit = max(1, min(1000, int(limit)))

        with self._uow_factory() as uow:
            tip_seq, tip_hash = uow.ledger.get_tip()
            raw_events = uow.ledger.list_events_since(
                safe_since,
                entity_id=entity_id,
                limit=safe_limit,
            )
            visibility_cache: dict[str, bool] = {}
            visible_events = []
            max_scanned_seq = safe_since

            for ev in raw_events:
                max_scanned_seq = max(max_scanned_seq, ev.seq)
                if ev.law_id not in visibility_cache:
                    law = uow.laws.get_by_id(ev.law_id)
                    visibility_cache[ev.law_id] = bool(
                        law is not None
                        and ConsumerAccessPolicy.can_read_law(
                            caller, law, include_drafts=allow_drafts
                        )
                    )
                if visibility_cache[ev.law_id]:
                    visible_events.append(ev)

        return ChangeFeedPage(
            events=tuple(visible_events),
            next_seq=max_scanned_seq,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
        )
