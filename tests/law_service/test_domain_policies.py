"""Step 1 verification tests: ConsumerTierPolicy (Central Authority vs Gov / Semi-Gov / Private)."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from law_service.domain import (
    ClearanceLevel,
    ConsumerAccessPolicy,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    Law,
    LawStatus,
    UnauthorizedActionError,
)


def _utc(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 9, 0, 0, tzinfo=timezone.utc)


def _make_law(
    law_id: str,
    *,
    status: LawStatus = LawStatus.ACTIVE,
    clearance: ClearanceLevel = ClearanceLevel.PUBLIC,
    domains: tuple[str, ...] = ("investment",),
) -> Law:
    return Law.enact_or_draft(
        law_id=law_id,
        law_number=f"Ref {law_id}",
        title_ar=f"عنوان {law_id}",
        year=2025,
        instrument_type=InstrumentType.PARLIAMENTARY_LAW,
        issuing_authority="People's Assembly",
        effective_from=date(2025, 1, 1),
        initial_status=status,
        clearance_level=clearance,
        domains=domains,
        actor_id="official-gazette",
        occurred_at=_utc(2025, 1, 1),
    )


def test_only_central_authority_may_write() -> None:
    central = ConsumerPrincipal(
        consumer_id="official-gazette",
        tier=ConsumerTier.CENTRAL_AUTHORITY,
        clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
        can_view_drafts=True,
    )
    gov = ConsumerPrincipal(
        consumer_id="ministry-of-finance",
        tier=ConsumerTier.GOV_MINISTRY,
        entity_id="ministry_of_finance",
        clearance=ClearanceLevel.GOV_INTERNAL,
    )
    semi_gov = ConsumerPrincipal(
        consumer_id="public-electricity-corp",
        tier=ConsumerTier.SEMI_GOV,
        clearance=ClearanceLevel.SEMI_GOV_RESTRICTED,
    )
    private = ConsumerPrincipal(
        consumer_id="law-firm-alpha",
        tier=ConsumerTier.PRIVATE,
        clearance=ClearanceLevel.PUBLIC,
    )

    # Central authority passes write gate
    ConsumerAccessPolicy.assert_can_write(central, action="amend_article")

    # Every non-authority tier is strictly read-only
    for read_only_principal in (gov, semi_gov, private):
        with pytest.raises(UnauthorizedActionError):
            ConsumerAccessPolicy.assert_can_write(read_only_principal, action="amend_article")


def test_clearance_ceilings_and_draft_isolation_across_tiers() -> None:
    public_law = _make_law("LAW-1-2025", clearance=ClearanceLevel.PUBLIC)
    semi_gov_law = _make_law("DECREE-2-2025", clearance=ClearanceLevel.SEMI_GOV_RESTRICTED)
    gov_internal_law = _make_law("DECREE-3-2025", clearance=ClearanceLevel.GOV_INTERNAL)
    draft_law = _make_law("LAW-4-2025", status=LawStatus.DRAFT, clearance=ClearanceLevel.PUBLIC)

    # Even if a PRIVATE principal erroneously passes SOVEREIGN_AUTHORITY clearance + can_view_drafts=True,
    # TIER_CLEARANCE_CEILING caps it at PUBLIC and blocks DRAFT access.
    overclaiming_private = ConsumerPrincipal(
        consumer_id="rogue-private-client",
        tier=ConsumerTier.PRIVATE,
        clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
        can_view_drafts=True,
    )
    assert overclaiming_private.effective_clearance == ClearanceLevel.PUBLIC

    visible_private = ConsumerAccessPolicy.filter_visible_laws(
        overclaiming_private,
        [public_law, semi_gov_law, gov_internal_law, draft_law],
        include_drafts=True,
    )
    assert [l.id.value for l in visible_private] == ["LAW-1-2025"]

    semi_gov = ConsumerPrincipal(
        consumer_id="chamber-commerce",
        tier=ConsumerTier.SEMI_GOV,
        clearance=ClearanceLevel.SEMI_GOV_RESTRICTED,
    )
    visible_semi = ConsumerAccessPolicy.filter_visible_laws(
        semi_gov,
        [public_law, semi_gov_law, gov_internal_law, draft_law],
        include_drafts=True,
    )
    assert [l.id.value for l in visible_semi] == ["LAW-1-2025", "DECREE-2-2025"]

    gov = ConsumerPrincipal(
        consumer_id="ministry-of-economy",
        tier=ConsumerTier.GOV_MINISTRY,
        clearance=ClearanceLevel.GOV_INTERNAL,
        can_view_drafts=True,  # still blocked because tier != CENTRAL_AUTHORITY
    )
    visible_gov = ConsumerAccessPolicy.filter_visible_laws(
        gov,
        [public_law, semi_gov_law, gov_internal_law, draft_law],
        include_drafts=True,
    )
    assert [l.id.value for l in visible_gov] == ["LAW-1-2025", "DECREE-2-2025", "DECREE-3-2025"]

    central = ConsumerPrincipal(
        consumer_id="official-gazette",
        tier=ConsumerTier.CENTRAL_AUTHORITY,
        clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
        can_view_drafts=True,
    )
    # Without include_drafts=True, even Central Authority gets published laws by default
    assert len(
        ConsumerAccessPolicy.filter_visible_laws(
            central,
            [public_law, semi_gov_law, gov_internal_law, draft_law],
            include_drafts=False,
        )
    ) == 3
    # With include_drafts=True, Central Authority sees drafts too
    assert len(
        ConsumerAccessPolicy.filter_visible_laws(
            central,
            [public_law, semi_gov_law, gov_internal_law, draft_law],
            include_drafts=True,
        )
    ) == 4


def test_domain_scoping_allows_configured_and_universal_domains() -> None:
    tax_law = _make_law("LAW-10-2025", domains=("tax",))
    criminal_law = _make_law("LAW-11-2025", domains=("criminal",))
    constitutional_law = _make_law("CONST-2012", domains=("constitutional",))

    scoped_private = ConsumerPrincipal(
        consumer_id="tax-fintech-bot",
        tier=ConsumerTier.PRIVATE,
        allowed_domains=frozenset({"tax", "financial"}),
    )

    visible = ConsumerAccessPolicy.filter_visible_laws(
        scoped_private,
        [tax_law, criminal_law, constitutional_law],
    )
    assert [l.id.value for l in visible] == ["LAW-10-2025", "CONST-2012"]
    with pytest.raises(UnauthorizedActionError):
        ConsumerAccessPolicy.assert_can_read_law(scoped_private, criminal_law)
