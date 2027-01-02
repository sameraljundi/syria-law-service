"""Declarative lifecycle Finite State Machines and Norm-Hierarchy guards."""
from __future__ import annotations

from typing import Optional

from law_service.domain.errors import (
    InvalidStateTransitionError,
    NormHierarchyViolationError,
)
from law_service.domain.value_objects import (
    ArticleAction,
    ArticleStatus,
    AuthorityRank,
    CanonicalLawId,
    InstrumentType,
    LawAction,
    LawStatus,
)

# Declarative Law lifecycle transition matrix: (current_status, action) -> next_status
# Note: (SUSPENDED, RESUME) restores MODIFIED if the law already has amendments, else ACTIVE.
LAW_TRANSITIONS: dict[tuple[LawStatus, LawAction], LawStatus] = {
    (LawStatus.DRAFT, LawAction.SCHEDULE): LawStatus.SCHEDULED,
    (LawStatus.DRAFT, LawAction.ACTIVATE): LawStatus.ACTIVE,
    (LawStatus.SCHEDULED, LawAction.ACTIVATE): LawStatus.ACTIVE,
    (LawStatus.SCHEDULED, LawAction.CANCEL): LawStatus.CANCELLED,
    (LawStatus.ACTIVE, LawAction.AMEND): LawStatus.MODIFIED,
    (LawStatus.MODIFIED, LawAction.AMEND): LawStatus.MODIFIED,
    (LawStatus.ACTIVE, LawAction.SUSPEND): LawStatus.SUSPENDED,
    (LawStatus.MODIFIED, LawAction.SUSPEND): LawStatus.SUSPENDED,
    (LawStatus.SUSPENDED, LawAction.RESUME): LawStatus.ACTIVE,
    (LawStatus.ACTIVE, LawAction.CANCEL): LawStatus.CANCELLED,
    (LawStatus.MODIFIED, LawAction.CANCEL): LawStatus.CANCELLED,
    (LawStatus.SUSPENDED, LawAction.CANCEL): LawStatus.CANCELLED,
    (LawStatus.ACTIVE, LawAction.REPLACE): LawStatus.REPLACED,
    (LawStatus.MODIFIED, LawAction.REPLACE): LawStatus.REPLACED,
    (LawStatus.SUSPENDED, LawAction.REPLACE): LawStatus.REPLACED,
}

# Declarative ArticleVersion lifecycle transition matrix
ARTICLE_TRANSITIONS: dict[tuple[ArticleStatus, ArticleAction], ArticleStatus] = {
    (ArticleStatus.DRAFT, ArticleAction.SCHEDULE): ArticleStatus.SCHEDULED,
    (ArticleStatus.DRAFT, ArticleAction.ACTIVATE): ArticleStatus.ACTIVE,
    (ArticleStatus.SCHEDULED, ArticleAction.ACTIVATE): ArticleStatus.ACTIVE,
    (ArticleStatus.SCHEDULED, ArticleAction.CANCEL): ArticleStatus.CANCELLED,
    (ArticleStatus.ACTIVE, ArticleAction.SUSPEND): ArticleStatus.SUSPENDED,
    (ArticleStatus.SUSPENDED, ArticleAction.RESUME): ArticleStatus.ACTIVE,
    (ArticleStatus.ACTIVE, ArticleAction.REPLACE): ArticleStatus.REPLACED,
    (ArticleStatus.SUSPENDED, ArticleAction.REPLACE): ArticleStatus.REPLACED,
    (ArticleStatus.ACTIVE, ArticleAction.CANCEL): ArticleStatus.CANCELLED,
    (ArticleStatus.SUSPENDED, ArticleAction.CANCEL): ArticleStatus.CANCELLED,
}

_ACTIONS_REQUIRING_ACTING_LAW: frozenset[LawAction] = frozenset(
    {
        LawAction.AMEND,
        LawAction.REPLACE,
    }
)


def allowed_law_actions(status: LawStatus) -> tuple[LawAction, ...]:
    return tuple(action for (st, action) in LAW_TRANSITIONS if st == status)


def allowed_article_actions(status: ArticleStatus) -> tuple[ArticleAction, ...]:
    return tuple(action for (st, action) in ARTICLE_TRANSITIONS if st == status)


def validate_authority_hierarchy(
    acting_instrument: InstrumentType,
    target_instrument: InstrumentType,
    action_label: str,
) -> None:
    """Enforce Kelsenian norm hierarchy: lower-ranking norms cannot amend/repeal/suspend higher norms."""
    acting_rank: AuthorityRank = acting_instrument.authority_rank
    target_rank: AuthorityRank = target_instrument.authority_rank
    if not acting_rank.can_modify_or_repeal(target_rank):
        raise NormHierarchyViolationError(
            f"Norm hierarchy violation on '{action_label}': {acting_instrument.value} "
            f"(rank={int(acting_rank)}) cannot modify or repeal {target_instrument.value} "
            f"(rank={int(target_rank)})"
        )


def next_law_status(
    current: LawStatus,
    action: LawAction,
    *,
    has_amendments: bool = False,
    target_law_id: Optional[str] = None,
    target_instrument: Optional[InstrumentType] = None,
    acting_law_id: Optional[str] = None,
    acting_instrument: Optional[InstrumentType] = None,
    require_acting_law: Optional[bool] = None,
) -> LawStatus:
    """Validate and compute the next LawStatus under FSM + norm-hierarchy guards."""
    key = (current, action)
    if key not in LAW_TRANSITIONS:
        raise InvalidStateTransitionError(
            f"Illegal Law transition: cannot apply action '{action.value}' from status '{current.value}'"
        )

    is_constitution_mutation = (
        target_instrument == InstrumentType.CONSTITUTION
        and action in (
            LawAction.AMEND,
            LawAction.REPLACE,
            LawAction.CANCEL,
            LawAction.SUSPEND,
            LawAction.RESUME,
        )
    )

    # Enacted-law mutations (and any Constitution cancellation/mutation) require an authoritative acting instrument
    if is_constitution_mutation:
        requires_acting = True
    elif require_acting_law is None:
        requires_acting = action in _ACTIONS_REQUIRING_ACTING_LAW or (
            action in (LawAction.CANCEL, LawAction.SUSPEND, LawAction.RESUME)
            and current != LawStatus.SCHEDULED
        )
    else:
        requires_acting = require_acting_law

    if acting_law_id is not None:
        norm_acting = CanonicalLawId(acting_law_id).value
        if target_law_id is not None and norm_acting == CanonicalLawId(target_law_id).value:
            raise InvalidStateTransitionError(
                f"Law '{norm_acting}' cannot apply action '{action.value}' to itself"
            )

    if requires_acting:
        if not acting_law_id:
            raise InvalidStateTransitionError(
                f"Law action '{action.value}' from '{current.value}' requires an acting_law_id"
            )
        if acting_instrument is None:
            raise InvalidStateTransitionError(
                f"Law action '{action.value}' from '{current.value}' requires an acting_instrument"
            )
        if target_instrument is None:
            raise InvalidStateTransitionError(
                f"Law action '{action.value}' from '{current.value}' requires a target_instrument"
            )

    if acting_instrument is not None and target_instrument is not None:
        validate_authority_hierarchy(acting_instrument, target_instrument, action.value)

    if current == LawStatus.SUSPENDED and action == LawAction.RESUME and has_amendments:
        return LawStatus.MODIFIED

    return LAW_TRANSITIONS[key]


def next_article_status(
    current: ArticleStatus,
    action: ArticleAction,
) -> ArticleStatus:
    """Validate and compute the next ArticleStatus."""
    key = (current, action)
    if key not in ARTICLE_TRANSITIONS:
        raise InvalidStateTransitionError(
            f"Illegal Article transition: cannot apply action '{action.value}' from status '{current.value}'"
        )
    return ARTICLE_TRANSITIONS[key]
