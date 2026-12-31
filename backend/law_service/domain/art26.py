"""Law No. 5 of 2004 Article 26 validation & persistent staging queue models (pure stdlib)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Sequence


@dataclass(frozen=True)
class IssuerSequenceRecord:
    """Minimal record of a previously issued instrument from the same authority."""

    law_id: str
    issuing_authority: str
    law_number: str
    year: int
    issued_date: date


@dataclass(frozen=True)
class Article26Violation:
    """Violation of Law No. 5 of 2004 Article 26 (duplicate number or backdated decision)."""

    rule: str  # "duplicate_number" | "backdated_decision"
    detail: str
    conflicting_law_id: str


def check_article_26_compliance(
    candidate: IssuerSequenceRecord,
    existing_same_issuer: Sequence[IssuerSequenceRecord],
) -> list[Article26Violation]:
    """Check whether `candidate` violates Law No. 5/2004 Article 26.

    Under Article 26, every instrument bearing a duplicate number from the same authority
    in the same year or carrying a date earlier than the latest prior decision from the same
    authority is void ipso jure and must be quarantined for legal review.
    """
    violations: list[Article26Violation] = []
    norm_issuer = candidate.issuing_authority.strip().casefold()
    norm_num = candidate.law_number.strip().casefold()

    latest_prior: Optional[IssuerSequenceRecord] = None
    for rec in existing_same_issuer:
        if rec.law_id == candidate.law_id:
            continue
        if rec.issuing_authority.strip().casefold() != norm_issuer:
            continue
        if rec.year == candidate.year and rec.law_number.strip().casefold() == norm_num:
            violations.append(
                Article26Violation(
                    rule="duplicate_number",
                    detail=(
                        f"Duplicate number '{candidate.law_number}' for issuer "
                        f"'{candidate.issuing_authority}' in {candidate.year} "
                        f"(conflicts with {rec.law_id})"
                    ),
                    conflicting_law_id=rec.law_id,
                )
            )
        if rec.year == candidate.year:
            if latest_prior is None or rec.issued_date > latest_prior.issued_date:
                latest_prior = rec

    if latest_prior is not None and candidate.issued_date < latest_prior.issued_date:
        violations.append(
            Article26Violation(
                rule="backdated_decision",
                detail=(
                    f"Date {candidate.issued_date} precedes latest decision "
                    f"{latest_prior.law_id} ({latest_prior.issued_date}) from "
                    f"'{candidate.issuing_authority}'"
                ),
                conflicting_law_id=latest_prior.law_id,
            )
        )

    return violations
