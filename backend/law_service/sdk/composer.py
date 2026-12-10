"""Norm Precedence Composer: layers Module B (Entity Admin Decrees <=50) strictly below Module A (>=60)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import Optional

from law_service.domain import (
    ENTITY_ADMIN_MAX_RANK,
    CitationRef,
    ClearanceLevel,
    ConsumerPrincipal,
    ImpactCheckResult,
    InvalidValueObjectError,
    LawSearchFilter,
    LawSearchHit,
    NationalLawPort,
)


@dataclass(frozen=True)
class EntityAdminDecree:
    """Subordinate Administrative Decree, Ministerial Decision, or Circular owned by Module B."""

    decree_id: str
    entity_id: str
    title_ar: str
    text_ar: str
    authority_rank: int = 50  # 50 = Ministerial Decision, 30 = Internal Circular
    title_en: Optional[str] = None
    text_en: Optional[str] = None
    clearance_level: ClearanceLevel = ClearanceLevel.GOV_INTERNAL
    effective_from: date = date(2020, 1, 1)
    effective_to: Optional[date] = None
    legal_basis: tuple[CitationRef, ...] = ()
    score: float = 0.5

    def __post_init__(self) -> None:
        if not self.decree_id or not self.decree_id.strip():
            raise InvalidValueObjectError("EntityAdminDecree.decree_id cannot be empty")
        if not self.entity_id or not self.entity_id.strip():
            raise InvalidValueObjectError("EntityAdminDecree.entity_id cannot be empty")
        if not (1 <= int(self.authority_rank) <= ENTITY_ADMIN_MAX_RANK):
            raise InvalidValueObjectError(
                f"Module B EntityAdminDecree.authority_rank must be in 1..{ENTITY_ADMIN_MAX_RANK}; "
                f"got {self.authority_rank}. Higher instruments (>=60) belong exclusively in Module A."
            )
        object.__setattr__(self, "entity_id", self.entity_id.strip().lower())


class EntityDecreePort(ABC):
    """Plug-in contract implemented by any Entity/Ministry Pack (Module B)."""

    @abstractmethod
    def search_entity_decrees(
        self,
        query: str,
        *,
        entity_id: str,
        as_of_date: date,
        max_clearance: ClearanceLevel,
        limit: int = 10,
    ) -> list[EntityAdminDecree]:
        """Return active Entity Admin Decrees scoped to `entity_id` and `max_clearance`."""


@dataclass(frozen=True)
class AnnotatedEntityDecree:
    """Module B Admin Decree annotated with superior-norm alignment status from Module A."""

    decree: EntityAdminDecree
    sync_status: str  # "ALIGNED" | "NEEDS_LEGAL_REVIEW"
    needs_legal_review: bool
    impact_results: tuple[ImpactCheckResult, ...]


@dataclass(frozen=True)
class ComposedLegalContext:
    """Hierarchical legal context handed to an LLM runtime (`Module A > Module B`)."""

    query: str
    as_of_date: date
    national_norms: tuple[LawSearchHit, ...]
    entity_admin_norms: tuple[AnnotatedEntityDecree, ...]
    aligned_admin_norms: tuple[AnnotatedEntityDecree, ...]
    stale_admin_norms: tuple[AnnotatedEntityDecree, ...]
    conflicts_detected: int


class NormPrecedenceComposer:
    """Combines Module A (`NationalLawPort`) and Module B (`EntityDecreePort`) under strict norm hierarchy.

    Guarantees:
      1. Module A National Laws & Decrees (`rank >= 60`) ALWAYS rank above Module B Admin Orders (`rank <= 50`).
      2. Every Module B decree's `legal_basis` anchors are verified against Module A as of `as_of_date`.
      3. Any Module B decree anchored to an amended/repealed/suspended superior law is flagged
         `NEEDS_LEGAL_REVIEW` and segregated into `stale_admin_norms` so the AI warns instead of hallucinating.
    """

    def __init__(
        self,
        national_port: NationalLawPort,
        entity_port: Optional[EntityDecreePort] = None,
    ) -> None:
        self._national = national_port
        self._entity = entity_port

    def compose(
        self,
        query: str,
        *,
        as_of_date: Optional[date] = None,
        entity_id: Optional[str] = None,
        domains: tuple[str, ...] = (),
        principal: Optional[ConsumerPrincipal] = None,
        national_limit: int = 10,
        entity_limit: int = 10,
    ) -> ComposedLegalContext:
        effective_as_of = as_of_date or date.today()
        target_entity = entity_id or (principal.entity_id if principal else None)

        # 1. Superior national norms from Module A (always ranked highest)
        national_hits = self._national.search_laws(
            LawSearchFilter(
                query=query,
                as_of_date=effective_as_of,
                domains=domains,
                entity_id=target_entity if entity_id else None,
                limit=national_limit,
            ),
            principal=principal,
        )
        ordered_national = tuple(
            sorted(
                national_hits,
                key=lambda h: (-h.authority_rank, -h.score, h.law_id),
            )
        )

        # 2. Subordinate entity admin decrees from Module B
        if self._entity is None or not target_entity:
            return ComposedLegalContext(
                query=query,
                as_of_date=effective_as_of,
                national_norms=ordered_national,
                entity_admin_norms=(),
                aligned_admin_norms=(),
                stale_admin_norms=(),
                conflicts_detected=0,
            )

        max_clearance = (
            principal.effective_clearance if principal is not None else ClearanceLevel.PUBLIC
        )
        raw_decrees = self._entity.search_entity_decrees(
            query,
            entity_id=target_entity,
            as_of_date=effective_as_of,
            max_clearance=max_clearance,
            limit=entity_limit,
        )
        # Double-enforce clearance & entity scope even if Module B adapter was permissive
        eligible_decrees = [
            d
            for d in raw_decrees
            if d.entity_id == target_entity.strip().lower()
            and int(d.clearance_level) <= int(max_clearance)
        ]

        # Batch-verify every legal_basis anchor in ONE call against Module A
        all_anchors: list[CitationRef] = []
        anchor_slices: list[tuple[int, int]] = []
        for decree in eligible_decrees:
            start = len(all_anchors)
            all_anchors.extend(decree.legal_basis)
            anchor_slices.append((start, len(all_anchors)))

        impact_results = (
            self._national.check_citation_impacts(
                all_anchors,
                as_of_date=effective_as_of,
                principal=principal,
            )
            if all_anchors
            else []
        )

        annotated: list[AnnotatedEntityDecree] = []
        for decree, (start, end) in zip(eligible_decrees, anchor_slices):
            decree_impacts = tuple(impact_results[start:end])
            needs_review = any(imp.needs_legal_review for imp in decree_impacts)
            annotated.append(
                AnnotatedEntityDecree(
                    decree=decree,
                    sync_status="NEEDS_LEGAL_REVIEW" if needs_review else "ALIGNED",
                    needs_legal_review=needs_review,
                    impact_results=decree_impacts,
                )
            )

        # Sort Module B decrees: aligned & higher rank first; stale flagged decrees ordered after
        annotated.sort(
            key=lambda a: (
                a.needs_legal_review,
                -a.decree.authority_rank,
                -a.decree.score,
                a.decree.decree_id,
            )
        )
        aligned = tuple(a for a in annotated if not a.needs_legal_review)
        stale = tuple(a for a in annotated if a.needs_legal_review)

        return ComposedLegalContext(
            query=query,
            as_of_date=effective_as_of,
            national_norms=ordered_national,
            entity_admin_norms=tuple(annotated),
            aligned_admin_norms=aligned,
            stale_admin_norms=stale,
            conflicts_detected=len(stale),
        )
