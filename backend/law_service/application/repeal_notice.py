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

    @staticmethod
    def _is_amendment_consolidated(law: Law, source_law_id: str, article_number: Optional[str]) -> bool:
        versions = (
            law.article_history(article_number)
            if article_number is not None
            else law.all_article_versions()
        )
        return any(
            v.enacted_by_law_id == source_law_id or v.superseded_by_law_id == source_law_id
            for v in versions
        )

    def flag_impact(self, result: ImpactCheckResult, law: Law, as_of: date) -> ImpactCheckResult:
        """Ask for legal review when a citation points at a possibly repealed or amended law."""
        if not law.status_as_of(as_of).is_in_force:
            return result

        relations = [
            rel
            for rel in self._uow.relations.get_relations_for_law(law.id.value)
            if rel.target_law_id == law.id.value and rel.effective_date <= as_of
        ]

        # 1. Confirmed repeal/supersession link recorded in relations before status transition
        confirmed_repeals = sorted(
            [
                rel
                for rel in relations
                if rel.relation_type in _REPEALING
                and not rel.note.startswith(UNCONFIRMED_LINK_MARKER)
            ],
            key=lambda r: (r.effective_date, r.source_law_id),
        )
        if confirmed_repeals and result.status == ImpactStatus.ALIGNED:
            readable_rep = [r.source_law_id for r in confirmed_repeals if self._can_read(r.source_law_id)]
            by_clause = f" by {', '.join(dict.fromkeys(readable_rep))}" if readable_rep else ""
            result = replace(
                result,
                status=ImpactStatus.REPEALED_SUPERIOR,
                needs_legal_review=True,
                affecting_law_id=readable_rep[0] if readable_rep else result.affecting_law_id,
                effective_change_date=confirmed_repeals[-1].effective_date,
                detail=f"{result.detail} Confirmed repeal link recorded{by_clause}.".strip(),
            )

        # 2. Incoming AMENDS relations relevant to the cited law or article
        cited_article = result.citation.article_number
        all_amends = sorted(
            [rel for rel in relations if rel.relation_type == RelationType.AMENDS],
            key=lambda r: (r.effective_date, r.source_law_id),
        )
        confirmed_unconsolidated = [
            rel
            for rel in all_amends
            if not rel.note.startswith(UNCONFIRMED_LINK_MARKER)
            and (
                cited_article is None
                or not rel.target_articles
                or cited_article in rel.target_articles
            )
            and not self._is_amendment_consolidated(law, rel.source_law_id, cited_article)
        ]
        unconfirmed_amends = [
            rel for rel in all_amends if rel.note.startswith(UNCONFIRMED_LINK_MARKER)
        ]

        if confirmed_unconsolidated and result.status == ImpactStatus.ALIGNED:
            readable_ids = list(
                dict.fromkeys(
                    r.source_law_id for r in confirmed_unconsolidated if self._can_read(r.source_law_id)
                )
            )
            by_clause = f" by {', '.join(readable_ids)}" if readable_ids else ""
            result = replace(
                result,
                status=ImpactStatus.AMENDED_SUPERIOR,
                needs_legal_review=True,
                affecting_law_id=readable_ids[0] if readable_ids else result.affecting_law_id,
                effective_change_date=confirmed_unconsolidated[-1].effective_date,
                detail=(
                    f"{result.detail} Amended{by_clause}: recorded amendment has not yet been "
                    "consolidated into the article text."
                ).strip(),
            )
        elif unconfirmed_amends and result.status == ImpactStatus.ALIGNED:
            direct_unconfirmed = [
                rel
                for rel in unconfirmed_amends
                if cited_article is None
                or not rel.target_articles
                or cited_article in rel.target_articles
            ]
            chosen = direct_unconfirmed or unconfirmed_amends
            readable_ids = list(
                dict.fromkeys(r.source_law_id for r in chosen if self._can_read(r.source_law_id))
            )
            by_clause = f" by {', '.join(readable_ids)}" if readable_ids else ""
            if direct_unconfirmed:
                amend_msg = f"Amendment not confirmed: this law may have been amended{by_clause}."
            else:
                amend_msg = (
                    f"Amendment not confirmed: this law has unconfirmed amendment links{by_clause}; "
                    f"verify whether Article {cited_article} was affected."
                )
            result = replace(
                result,
                needs_legal_review=True,
                affecting_law_id=result.affecting_law_id
                or (readable_ids[0] if readable_ids else None),
                effective_change_date=result.effective_change_date or chosen[-1].effective_date,
                detail=f"{result.detail} {amend_msg}".strip(),
            )

        # 3. Unconfirmed repeal notice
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
