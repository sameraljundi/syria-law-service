"""Specification / Policy contracts for consumer authorization across Gov, Semi-Gov, and Private tiers."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

from law_service.domain.errors import InvalidValueObjectError, UnauthorizedActionError
from law_service.domain.models import Law
from law_service.domain.value_objects import ClearanceLevel, ConsumerTier, LawStatus

# Maximum clearance ceiling granted to each consumer tier regardless of token claims
TIER_CLEARANCE_CEILING: dict[ConsumerTier, ClearanceLevel] = {
    ConsumerTier.CENTRAL_AUTHORITY: ClearanceLevel.SOVEREIGN_AUTHORITY,
    ConsumerTier.GOV_MINISTRY: ClearanceLevel.GOV_INTERNAL,
    ConsumerTier.SEMI_GOV: ClearanceLevel.SEMI_GOV_RESTRICTED,
    ConsumerTier.PRIVATE: ClearanceLevel.PUBLIC,
}

# Universal cross-cutting legal domains always readable if clearance permits
UNIVERSAL_LEGAL_DOMAINS: frozenset[str] = frozenset({"general", "constitutional", "constitution"})


@dataclass(frozen=True)
class ConsumerPrincipal:
    """Authenticated caller identity plugging into the National Law Service."""

    consumer_id: str
    tier: ConsumerTier
    entity_id: Optional[str] = None
    clearance: ClearanceLevel = ClearanceLevel.PUBLIC
    allowed_domains: frozenset[str] = field(default_factory=frozenset)
    can_view_drafts: bool = False
    rate_limit_per_minute: int = 120

    def __post_init__(self) -> None:
        if not self.consumer_id or not self.consumer_id.strip():
            raise InvalidValueObjectError("ConsumerPrincipal.consumer_id cannot be empty")
        object.__setattr__(self, "consumer_id", self.consumer_id.strip())
        if self.entity_id is not None:
            object.__setattr__(self, "entity_id", self.entity_id.strip().lower() or None)
        norm_domains = frozenset(d.strip().lower() for d in self.allowed_domains if d and d.strip())
        object.__setattr__(self, "allowed_domains", norm_domains)
        if self.rate_limit_per_minute < 1:
            raise InvalidValueObjectError("rate_limit_per_minute must be >= 1")

    @property
    def effective_clearance(self) -> ClearanceLevel:
        ceiling = TIER_CLEARANCE_CEILING[self.tier]
        return ClearanceLevel(min(int(self.clearance), int(ceiling)))

    @property
    def is_write_authority(self) -> bool:
        return self.tier == ConsumerTier.CENTRAL_AUTHORITY


DEFAULT_PUBLIC_PRINCIPAL = ConsumerPrincipal(
    consumer_id="anonymous-public",
    tier=ConsumerTier.PRIVATE,
    clearance=ClearanceLevel.PUBLIC,
)


class ConsumerAccessPolicy:
    """Enforces single-owner write authority and tiered read visibility (clearance, drafts, domains)."""

    @staticmethod
    def assert_can_write(principal: ConsumerPrincipal, action: str = "mutate_law") -> None:
        if not principal.is_write_authority:
            raise UnauthorizedActionError(
                f"Consumer '{principal.consumer_id}' (tier={principal.tier.value}) is strictly read-only "
                f"and cannot execute write action '{action}'"
            )

    @staticmethod
    def can_read_law(
        principal: ConsumerPrincipal,
        law: Law,
        *,
        include_drafts: bool = False,
    ) -> bool:
        # 1. Clearance ceiling enforcement
        if int(law.clearance_level) > int(principal.effective_clearance):
            return False

        # 2. Draft visibility: strictly limited to CENTRAL_AUTHORITY when explicitly requested
        if law.status == LawStatus.DRAFT:
            if not (
                principal.tier == ConsumerTier.CENTRAL_AUTHORITY
                and principal.can_view_drafts
                and include_drafts
            ):
                return False

        # 3. Domain scope restriction (empty allowed_domains = unrestricted across permitted clearance)
        if principal.allowed_domains:
            law_domains = set(law.domains)
            if not (law_domains & UNIVERSAL_LEGAL_DOMAINS) and not (
                law_domains & principal.allowed_domains
            ):
                return False

        return True

    @classmethod
    def assert_can_read_law(
        cls,
        principal: ConsumerPrincipal,
        law: Law,
        *,
        include_drafts: bool = False,
    ) -> None:
        if not cls.can_read_law(principal, law, include_drafts=include_drafts):
            raise UnauthorizedActionError(
                f"Consumer '{principal.consumer_id}' (tier={principal.tier.value}) is not authorized "
                f"to access Law '{law.id.value}'"
            )

    @classmethod
    def filter_visible_laws(
        cls,
        principal: ConsumerPrincipal,
        laws: Iterable[Law],
        *,
        include_drafts: bool = False,
    ) -> list[Law]:
        return [
            law
            for law in laws
            if cls.can_read_law(principal, law, include_drafts=include_drafts)
        ]
