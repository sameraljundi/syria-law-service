"""Warns when a law still recorded as in force may have been repealed, pending the authority's confirmation."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Optional

from law_service.domain import (
    ConsumerAccessPolicy,
    ConsumerPrincipal,
    ImpactCheckResult,
    ImpactStatus,
    Law,
    RelationType,
    RepealNotice,
    UnitOfWorkPort,
)

# Markers written by the corpus import. It records what it finds but never changes a law's status.
UNCONFIRMED_LINK_MARKER = "unconfirmed"
SOURCE_NOT_IN_FORCE_KEYWORD = "source_status:not_in_force"

_REPEALING = (RelationType.REPEALS, RelationType.SUPERSEDES)


class RepealNoticeBuilder:
    """Builds `RepealNotice`s for one caller within one unit of work."""

    def __init__(self, uow: UnitOfWorkPort, principal: ConsumerPrincipal) -> None:
        self._uow = uow
        self._principal = principal
        self._readable: dict[str, bool] = {}

    def _can_read(self, law_id: str) -> bool:
        if law_id not in self._readable:
            law = self._uow.laws.get_by_id(law_id)
            self._readable[law_id] = law is not None and ConsumerAccessPolicy.can_read_law(
                self._principal, law
            )
        return self._readable[law_id]

    def for_law(self, law: Law, as_of: date) -> Optional[RepealNotice]:
        """Return a notice only while `law` is recorded as in force on `as_of`."""
        if not law.status_as_of(as_of).is_in_force:
            return None

        source_flag = SOURCE_NOT_IN_FORCE_KEYWORD in law.keywords
        repealing_ids = sorted(
            {
                rel.source_law_id
                for rel in self._uow.relations.get_relations_for_law(law.id.value)
                if rel.target_law_id == law.id.value
                and rel.relation_type in _REPEALING
                and rel.note.startswith(UNCONFIRMED_LINK_MARKER)
                and rel.effective_date <= as_of
            }
        )
        if not source_flag and not repealing_ids:
            return None
        return RepealNotice(
            # A restricted repealing law still triggers the notice, but its ID is not disclosed
            possible_repealing_law_ids=tuple(i for i in repealing_ids if self._can_read(i)),
            source_says_not_in_force=source_flag,
        )

    def flag_impact(self, result: ImpactCheckResult, law: Law, as_of: date) -> ImpactCheckResult:
        """Ask for legal review when an otherwise aligned citation points at a possibly repealed law."""
        notice = self.for_law(law, as_of)
        if notice is None:
            return result
        if result.status != ImpactStatus.ALIGNED:
            return replace(result, repeal_notice=notice)
        return replace(
            result,
            needs_legal_review=True,
            repeal_notice=notice,
            detail=f"{result.detail} Repeal not confirmed: this law may have been repealed.".strip(),
        )
