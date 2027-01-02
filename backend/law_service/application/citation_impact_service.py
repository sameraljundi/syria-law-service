"""Citation verification and Module B superior-norm cascade impact service."""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional, Sequence

from law_service.application.repeal_notice import RepealNoticeBuilder
from law_service.domain import (
    DEFAULT_PUBLIC_PRINCIPAL,
    AmbiguousLawNameError,
    CitationRef,
    ConsumerAccessPolicy,
    ConsumerPrincipal,
    ImpactCheckResult,
    ImpactStatus,
    Law,
    LawRepositoryPort,
    UnitOfWorkPort,
)
from law_service.infrastructure.retrieval.alias_index import find_laws


class CitationImpactService:
    """Evaluates single citations and batches of Entity Admin Decree `legal_basis` anchors."""

    def __init__(self, uow_factory: Callable[[], UnitOfWorkPort]) -> None:
        self._uow_factory = uow_factory

    @staticmethod
    def _resolve_visible_law(
        law_id_or_alias: str,
        repo: LawRepositoryPort,
        principal: ConsumerPrincipal,
    ) -> Optional[Law]:
        def _can_read(candidate: Law) -> bool:
            return ConsumerAccessPolicy.can_read_law(principal, candidate, include_drafts=False)

        law = repo.get_by_id(law_id_or_alias)
        if law is not None:
            return law if _can_read(law) else None

        readable = [candidate for candidate in find_laws(law_id_or_alias, repo) if _can_read(candidate)]
        if len(readable) > 1:
            law_ids = ", ".join(sorted(candidate.id.value for candidate in readable))
            raise AmbiguousLawNameError(
                f"'{law_id_or_alias}' belongs to more than one law: {law_ids}. Use the full ID."
            )
        return readable[0] if readable else None

    def verify_citation(
        self,
        ref: CitationRef,
        *,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ImpactCheckResult:
        return self.check_citation_impacts([ref], as_of_date=as_of_date, principal=principal)[0]

    def check_citation_impacts(
        self,
        refs: Sequence[CitationRef],
        *,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[ImpactCheckResult]:
        if not refs:
            return []
        effective_as_of = as_of_date or date.today()
        caller = principal or DEFAULT_PUBLIC_PRINCIPAL

        results: list[ImpactCheckResult] = []
        law_cache: dict[str, Optional[Law]] = {}

        with self._uow_factory() as uow:
            notices = RepealNoticeBuilder(uow, caller)
            for ref in refs:
                if ref.law_id not in law_cache:
                    law_cache[ref.law_id] = self._resolve_visible_law(
                        ref.law_id, uow.laws, caller
                    )
                law = law_cache[ref.law_id]
                if law is None:
                    results.append(
                        ImpactCheckResult(
                            citation=ref,
                            status=ImpactStatus.NOT_FOUND,
                            needs_legal_review=True,
                            as_of_date=effective_as_of,
                            detail=f"Referenced law '{ref.law_id}' not found or not accessible",
                        )
                    )
                else:
                    results.append(
                        notices.flag_impact(
                            law.evaluate_citation_impact(ref, effective_as_of), law, effective_as_of
                        )
                    )

        return results
