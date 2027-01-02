"""Write-plane application service for Central Legal Authority lifecycle mutations."""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

from law_service.application.commands import (
    AmendArticleCommand,
    EnactLawCommand,
    RepealArticleCommand,
    TransitionLawCommand,
)
from law_service.application.dtos import CommandReceipt
from law_service.domain import (
    ArticleStatus,
    ArticleVersion,
    CanonicalLawId,
    ConsumerAccessPolicy,
    ConsumerPrincipal,
    EffectiveRange,
    InstrumentType,
    InvalidStateTransitionError,
    InvalidValueObjectError,
    Law,
    LawAction,
    LawNotFoundError,
    LawRelation,
    LawStatus,
    NormHierarchyViolationError,
    RelationType,
    UnitOfWorkPort,
)

_INITIAL_ARTICLE_STATUS_MAP: dict[LawStatus, ArticleStatus] = {
    LawStatus.DRAFT: ArticleStatus.DRAFT,
    LawStatus.SCHEDULED: ArticleStatus.SCHEDULED,
    LawStatus.ACTIVE: ArticleStatus.ACTIVE,
}


class LawCommandService:
    """Executes validated, audited write commands exclusively for `CENTRAL_AUTHORITY` principals."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWorkPort],
        *,
        on_law_mutated: Optional[Callable[[Law], None]] = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._on_law_mutated = on_law_mutated

    def _notify_mutated(self, *laws: Optional[Law]) -> None:
        if self._on_law_mutated is None:
            return
        for law in laws:
            if law is not None:
                self._on_law_mutated(law)

    @staticmethod
    def _resolve_acting_instrument(
        uow: UnitOfWorkPort,
        *,
        target_law: Law,
        acting_law_id: str,
        declared_instrument: Optional[InstrumentType],
        effective_date: date,
        action: str,
    ) -> InstrumentType:
        """Verify the acting law exists, is distinct, is in force on `effective_date`, and return its instrument type."""
        if acting_law_id == target_law.id.value:
            raise InvalidStateTransitionError(
                f"Law '{acting_law_id}' cannot apply action '{action}' to itself"
            )

        acting_law = uow.laws.get_by_id(acting_law_id)
        if acting_law is None:
            raise LawNotFoundError(
                f"Acting law '{acting_law_id}' not found for action '{action}'"
            )

        acting_status = acting_law.status_as_of(effective_date)
        if acting_law.status == LawStatus.DRAFT or not acting_status.is_in_force:
            raise InvalidStateTransitionError(
                f"Acting law '{acting_law_id}' is not in force on {effective_date} "
                f"(status='{acting_status.value}') for action '{action}'"
            )

        actual_instrument = acting_law.instrument_type
        if declared_instrument is not None and declared_instrument != actual_instrument:
            raise NormHierarchyViolationError(
                f"Declared acting_instrument '{declared_instrument.value}' does not match "
                f"stored instrument_type '{actual_instrument.value}' for acting law '{acting_law_id}'"
            )
        return actual_instrument

    def enact_law(
        self,
        command: EnactLawCommand,
        principal: ConsumerPrincipal,
    ) -> CommandReceipt:
        ConsumerAccessPolicy.assert_can_write(principal, action="enact_law")
        if command.initial_status not in _INITIAL_ARTICLE_STATUS_MAP:
            raise InvalidStateTransitionError(
                f"Cannot enact law directly into status '{command.initial_status.value}'"
            )

        cid = CanonicalLawId(command.law_id).value
        if command.supersedes_law_id:
            sup_check = CanonicalLawId(command.supersedes_law_id).value
            if sup_check == cid:
                raise InvalidStateTransitionError(f"Law '{cid}' cannot supersede itself")
            if command.initial_status != LawStatus.ACTIVE:
                raise InvalidStateTransitionError(
                    "Only an ACTIVE law can supersede an existing law on enactment; "
                    f"got initial_status='{command.initial_status.value}'"
                )

        art_status = _INITIAL_ARTICLE_STATUS_MAP[command.initial_status]
        if command.effective_to is not None and command.effective_to <= command.effective_from:
            raise InvalidValueObjectError("effective_to must be after effective_from")
        eff_range = EffectiveRange(
            effective_from=command.effective_from,
            effective_to=command.effective_to,
        )

        initial_articles = tuple(
            ArticleVersion(
                law_id=cid,
                article_number=item.article_number,
                version=1,
                title_ar=item.title_ar,
                title_en=item.title_en,
                text_ar=item.text_ar,
                text_en=item.text_en,
                status=art_status,
                effective_range=eff_range,
                enacted_by_law_id=cid,
                amendment_note=item.amendment_note,
            )
            for item in command.articles
        )

        new_law = Law.enact_or_draft(
            law_id=cid,
            law_number=command.law_number,
            title_ar=command.title_ar,
            title_en=command.title_en,
            year=command.year,
            instrument_type=command.instrument_type,
            issuing_authority=command.issuing_authority,
            effective_from=command.effective_from,
            effective_to=command.effective_to,
            initial_status=command.initial_status,
            articles=initial_articles,
            domains=command.domains,
            implementing_entities=command.implementing_entities,
            clearance_level=command.clearance_level,
            summary_ar=command.summary_ar,
            summary_en=command.summary_en,
            keywords=command.keywords,
            aliases=command.aliases,
            actor_id=principal.consumer_id,
            occurred_at=command.occurred_at,
            reason=command.reason,
        )

        superseded_law: Optional[Law] = None
        with self._uow_factory() as uow:
            if uow.laws.get_by_id(cid) is not None:
                raise InvalidValueObjectError(f"Law '{cid}' is already registered")

            if command.supersedes_law_id:
                sup_id = CanonicalLawId(command.supersedes_law_id).value
                superseded_law = uow.laws.get_by_id(sup_id)
                if superseded_law is None:
                    raise LawNotFoundError(f"Superseded law '{sup_id}' not found")
                if not new_law.status_as_of(command.effective_from).is_in_force:
                    raise InvalidStateTransitionError(
                        f"Superseding law '{cid}' is not in force on {command.effective_from}"
                    )
                superseded_law.replace(
                    superseding_law_id=cid,
                    superseding_instrument=new_law.instrument_type,
                    effective_date=command.effective_from,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=f"Superseded by {cid}",
                )
                uow.laws.save(superseded_law)

                uow.relations.add_relation(
                    LawRelation(
                        source_law_id=cid,
                        target_law_id=sup_id,
                        relation_type=RelationType.SUPERSEDES,
                        effective_date=command.effective_from,
                        note=command.reason,
                    )
                )

            uow.laws.save(new_law)
            tip_seq, tip_hash = uow.ledger.get_tip()
            uow.commit()

        self._notify_mutated(superseded_law, new_law)
        return CommandReceipt(
            law_id=new_law.id.value,
            status=new_law.status,
            aggregate_version=new_law.version,
            effective_date=command.effective_from,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
        )

    def amend_article(
        self,
        command: AmendArticleCommand,
        principal: ConsumerPrincipal,
    ) -> CommandReceipt:
        ConsumerAccessPolicy.assert_can_write(principal, action="amend_article")
        target_id = CanonicalLawId(command.target_law_id).value
        amending_id = CanonicalLawId(command.amending_law_id).value

        with self._uow_factory() as uow:
            law = uow.laws.get_by_id(target_id)
            if law is None:
                raise LawNotFoundError(f"Target law '{target_id}' not found")

            acting_instrument = self._resolve_acting_instrument(
                uow,
                target_law=law,
                acting_law_id=amending_id,
                declared_instrument=command.amending_instrument,
                effective_date=command.effective_date,
                action="amend_article",
            )
            new_ver = law.amend_article(
                article_number=command.article_number,
                new_text_ar=command.new_text_ar,
                new_text_en=command.new_text_en,
                title_ar=command.title_ar,
                title_en=command.title_en,
                amending_law_id=amending_id,
                amending_instrument=acting_instrument,
                effective_date=command.effective_date,
                actor_id=principal.consumer_id,
                occurred_at=command.occurred_at,
                amendment_note=command.amendment_note,
            )
            uow.laws.save(law)

            uow.relations.add_relation(
                LawRelation(
                    source_law_id=amending_id,
                    target_law_id=law.id.value,
                    relation_type=RelationType.AMENDS,
                    effective_date=command.effective_date,
                    target_articles=(new_ver.article_number,),
                    note=command.amendment_note or "",
                )
            )

            tip_seq, tip_hash = uow.ledger.get_tip()
            uow.commit()

        self._notify_mutated(law)
        return CommandReceipt(
            law_id=law.id.value,
            status=law.status,
            aggregate_version=law.version,
            effective_date=command.effective_date,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
            affected_article_number=new_ver.article_number,
            affected_article_version=new_ver.version,
        )

    def repeal_article(
        self,
        command: RepealArticleCommand,
        principal: ConsumerPrincipal,
    ) -> CommandReceipt:
        ConsumerAccessPolicy.assert_can_write(principal, action="repeal_article")
        target_id = CanonicalLawId(command.target_law_id).value
        repealing_id = CanonicalLawId(command.repealing_law_id).value

        with self._uow_factory() as uow:
            law = uow.laws.get_by_id(target_id)
            if law is None:
                raise LawNotFoundError(f"Target law '{target_id}' not found")

            acting_instrument = self._resolve_acting_instrument(
                uow,
                target_law=law,
                acting_law_id=repealing_id,
                declared_instrument=command.repealing_instrument,
                effective_date=command.effective_date,
                action="repeal_article",
            )
            cancelled_ver = law.repeal_article(
                article_number=command.article_number,
                repealing_law_id=repealing_id,
                repealing_instrument=acting_instrument,
                effective_date=command.effective_date,
                actor_id=principal.consumer_id,
                occurred_at=command.occurred_at,
                reason=command.reason,
            )
            uow.laws.save(law)

            uow.relations.add_relation(
                LawRelation(
                    source_law_id=repealing_id,
                    target_law_id=law.id.value,
                    relation_type=RelationType.AMENDS,
                    effective_date=command.effective_date,
                    target_articles=(cancelled_ver.article_number,),
                    note=command.reason or f"Repealed article {cancelled_ver.article_number}",
                )
            )

            tip_seq, tip_hash = uow.ledger.get_tip()
            uow.commit()

        self._notify_mutated(law)
        return CommandReceipt(
            law_id=law.id.value,
            status=law.status,
            aggregate_version=law.version,
            effective_date=command.effective_date,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
            affected_article_number=cancelled_ver.article_number,
            affected_article_version=cancelled_ver.version,
        )

    def transition_law(
        self,
        command: TransitionLawCommand,
        principal: ConsumerPrincipal,
    ) -> CommandReceipt:
        ConsumerAccessPolicy.assert_can_write(
            principal, action=f"transition_{command.action.value}"
        )
        target_id = CanonicalLawId(command.target_law_id).value
        acting_id = (
            CanonicalLawId(command.acting_law_id).value
            if command.acting_law_id is not None
            else None
        )

        with self._uow_factory() as uow:
            law = uow.laws.get_by_id(target_id)
            if law is None:
                raise LawNotFoundError(f"Target law '{target_id}' not found")

            relation_to_record: Optional[RelationType] = None

            if command.action == LawAction.SCHEDULE:
                law.schedule(
                    effective_from=command.effective_date,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=command.reason or "Scheduled for entry into force",
                )
            elif command.action == LawAction.ACTIVATE:
                law.activate(
                    effective_from=command.effective_date,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=command.reason or "Activated",
                )
            elif command.action == LawAction.SUSPEND:
                if not acting_id:
                    raise InvalidStateTransitionError("SUSPEND requires `acting_law_id`")
                acting_instrument = self._resolve_acting_instrument(
                    uow,
                    target_law=law,
                    acting_law_id=acting_id,
                    declared_instrument=command.acting_instrument,
                    effective_date=command.effective_date,
                    action=command.action.value,
                )
                law.suspend(
                    acting_law_id=acting_id,
                    acting_instrument=acting_instrument,
                    effective_from=command.effective_date,
                    effective_to=command.effective_to,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=command.reason,
                )
                relation_to_record = RelationType.SUSPENDS
            elif command.action == LawAction.RESUME:
                if not acting_id:
                    raise InvalidStateTransitionError("RESUME requires `acting_law_id`")
                acting_instrument = self._resolve_acting_instrument(
                    uow,
                    target_law=law,
                    acting_law_id=acting_id,
                    declared_instrument=command.acting_instrument,
                    effective_date=command.effective_date,
                    action=command.action.value,
                )
                law.resume(
                    acting_law_id=acting_id,
                    acting_instrument=acting_instrument,
                    resume_date=command.effective_date,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=command.reason,
                )
            elif command.action == LawAction.CANCEL:
                resolved_instrument: Optional[InstrumentType] = command.acting_instrument
                if acting_id is not None:
                    resolved_instrument = self._resolve_acting_instrument(
                        uow,
                        target_law=law,
                        acting_law_id=acting_id,
                        declared_instrument=command.acting_instrument,
                        effective_date=command.effective_date,
                        action=command.action.value,
                    )
                law.cancel(
                    repealing_law_id=acting_id,
                    repealing_instrument=resolved_instrument,
                    effective_date=command.effective_date,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=command.reason,
                )
                if acting_id:
                    relation_to_record = RelationType.REPEALS
            elif command.action == LawAction.REPLACE:
                if not acting_id:
                    raise InvalidStateTransitionError("REPLACE requires `acting_law_id`")
                acting_instrument = self._resolve_acting_instrument(
                    uow,
                    target_law=law,
                    acting_law_id=acting_id,
                    declared_instrument=command.acting_instrument,
                    effective_date=command.effective_date,
                    action=command.action.value,
                )
                law.replace(
                    superseding_law_id=acting_id,
                    superseding_instrument=acting_instrument,
                    effective_date=command.effective_date,
                    actor_id=principal.consumer_id,
                    occurred_at=command.occurred_at,
                    reason=command.reason,
                )
                relation_to_record = RelationType.SUPERSEDES
            else:
                raise InvalidStateTransitionError(
                    f"Action '{command.action.value}' must be dispatched via dedicated article commands"
                )

            uow.laws.save(law)
            if relation_to_record is not None and acting_id:
                uow.relations.add_relation(
                    LawRelation(
                        source_law_id=acting_id,
                        target_law_id=law.id.value,
                        relation_type=relation_to_record,
                        effective_date=command.effective_date,
                        note=command.reason,
                    )
                )

            tip_seq, tip_hash = uow.ledger.get_tip()
            uow.commit()

        self._notify_mutated(law)
        return CommandReceipt(
            law_id=law.id.value,
            status=law.status,
            aggregate_version=law.version,
            effective_date=command.effective_date,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
        )
