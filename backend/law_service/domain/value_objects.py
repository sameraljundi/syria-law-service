"""Immutable value objects and enumerations for the National Law Service domain."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, IntEnum
from typing import Optional

from law_service.domain.errors import InvalidValueObjectError
from law_service.domain.hashing import compute_content_hash, validate_sha256_hex

_CANONICAL_ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,127}$")
_ARTICLE_NUM_RE = re.compile(r"^[A-Za-z0-9\u0600-\u06FF][A-Za-z0-9\u0600-\u06FF._/-]{0,31}$")

# Module B (Entity / Ministry Admin Decrees & Circulars) lives below rank 60
ENTITY_ADMIN_MAX_RANK: int = 50


class AuthorityRank(IntEnum):
    """Legal norm hierarchy rank (Kelsenian / Syrian public law norm pyramid).

    Module A (`national-law-service`) owns national instruments (ranks 100..60).
    Module B (Ministry / Entity layers) owns subordinate administrative orders (ranks <= 50).
    """

    CONSTITUTION = 100
    PRIMARY_LEGISLATION = 90      # Parliamentary Laws & Legislative Decrees (force of law)
    PRESIDENTIAL_EXECUTIVE = 80   # Presidential / Regulatory Decrees
    CABINET_EXECUTIVE = 70        # Council of Ministers Resolutions
    NATIONAL_REGULATORY = 60      # Cross-entity National Regulations

    def can_modify_or_repeal(self, target_rank: "AuthorityRank | int") -> bool:
        """A legal instrument may amend, suspend, repeal, or supersede equal or lower rank only."""
        return int(self) >= int(target_rank)


class InstrumentType(str, Enum):
    """National legal instruments managed exclusively by Central Legal Authority (Module A)."""

    CONSTITUTION = "constitution"
    PARLIAMENTARY_LAW = "parliamentary_law"
    LEGISLATIVE_DECREE = "legislative_decree"
    PRESIDENTIAL_DECREE = "presidential_decree"
    CABINET_RESOLUTION = "cabinet_resolution"
    NATIONAL_REGULATION = "national_regulation"

    @property
    def authority_rank(self) -> AuthorityRank:
        return _INSTRUMENT_RANK_MAP[self]


_INSTRUMENT_RANK_MAP: dict[InstrumentType, AuthorityRank] = {
    InstrumentType.CONSTITUTION: AuthorityRank.CONSTITUTION,
    InstrumentType.PARLIAMENTARY_LAW: AuthorityRank.PRIMARY_LEGISLATION,
    InstrumentType.LEGISLATIVE_DECREE: AuthorityRank.PRIMARY_LEGISLATION,
    InstrumentType.PRESIDENTIAL_DECREE: AuthorityRank.PRESIDENTIAL_EXECUTIVE,
    InstrumentType.CABINET_RESOLUTION: AuthorityRank.CABINET_EXECUTIVE,
    InstrumentType.NATIONAL_REGULATION: AuthorityRank.NATIONAL_REGULATORY,
}


class LawStatus(str, Enum):
    """Durable lifecycle states of a Law / Decree."""

    DRAFT = "draft"
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    MODIFIED = "modified"
    SUSPENDED = "suspended"
    CANCELLED = "cancelled"
    REPLACED = "replaced"

    @property
    def is_in_force(self) -> bool:
        return self in (LawStatus.ACTIVE, LawStatus.MODIFIED)

    @property
    def is_terminal(self) -> bool:
        return self in (LawStatus.CANCELLED, LawStatus.REPLACED)


class TextStatus(str, Enum):
    """Machine-readable completeness and extraction-quality status for a law's text."""

    FULL_SPLIT = "full_split"
    FULL_UNSPLIT = "full_unsplit"
    OCR_SCAN = "ocr_scan"
    OCR_DOUBTFUL = "ocr_doubtful"
    MISSING_BODY = "missing_body"


class ArticleStatus(str, Enum):
    """Durable lifecycle states of an individual ArticleVersion."""

    DRAFT = "draft"
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    REPLACED = "replaced"
    CANCELLED = "cancelled"

    @property
    def is_in_force(self) -> bool:
        return self == ArticleStatus.ACTIVE

    @property
    def is_terminal(self) -> bool:
        return self in (ArticleStatus.REPLACED, ArticleStatus.CANCELLED)


class LawAction(str, Enum):
    """Explicit lifecycle commands on a Law aggregate."""

    SCHEDULE = "schedule"
    ACTIVATE = "activate"
    AMEND = "amend"
    SUSPEND = "suspend"
    RESUME = "resume"
    CANCEL = "cancel"
    REPLACE = "replace"


class ArticleAction(str, Enum):
    """Explicit lifecycle commands on an ArticleVersion entity."""

    SCHEDULE = "schedule"
    ACTIVATE = "activate"
    SUSPEND = "suspend"
    RESUME = "resume"
    REPLACE = "replace"
    CANCEL = "cancel"


class RelationType(str, Enum):
    """Directed legislative relationships between national instruments."""

    AMENDS = "amends"
    REPEALS = "repeals"
    SUPERSEDES = "supersedes"
    SUSPENDS = "suspends"
    IMPLEMENTS = "implements"
    REFERS_TO = "refers_to"

    @property
    def is_modifying(self) -> bool:
        return self in (
            RelationType.AMENDS,
            RelationType.REPEALS,
            RelationType.SUPERSEDES,
            RelationType.SUSPENDS,
        )


class ConsumerTier(str, Enum):
    """Plug-in consumer categories across government, semi-government, and private AI systems."""

    CENTRAL_AUTHORITY = "central_authority"  # Sole write authority (Official Gazette / MoJ)
    GOV_MINISTRY = "gov_ministry"            # Read-only government entity / ministry
    SEMI_GOV = "semi_gov"                    # Read-only semi-governmental body / public enterprise
    PRIVATE = "private"                      # Read-only private enterprise / legal tech


class ClearanceLevel(IntEnum):
    """Document visibility clearance levels."""

    PUBLIC = 10
    SEMI_GOV_RESTRICTED = 20
    GOV_INTERNAL = 30
    SOVEREIGN_AUTHORITY = 40


class ImpactStatus(str, Enum):
    """Cascade sync status of a downstream citation / Entity Admin Decree legal_basis."""

    ALIGNED = "aligned"
    AMENDED_SUPERIOR = "amended_superior"
    REPEALED_SUPERIOR = "repealed_superior"
    SUSPENDED_SUPERIOR = "suspended_superior"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class CanonicalLawId:
    """Normalized immutable identifier for a national legal instrument (e.g., 'LAW-18-2021')."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise InvalidValueObjectError("CanonicalLawId must be a string")
        normalized = self.value.strip().upper()
        if not _CANONICAL_ID_RE.match(normalized):
            raise InvalidValueObjectError(
                f"Invalid CanonicalLawId {self.value!r}; expected 2..128 chars matching [A-Z0-9._-]"
            )
        object.__setattr__(self, "value", normalized)

    def __str__(self) -> str:
        return self.value


def normalize_article_number(article_number: str) -> str:
    if not isinstance(article_number, str):
        raise InvalidValueObjectError("article_number must be a string")
    cleaned = article_number.strip()
    if not cleaned or not _ARTICLE_NUM_RE.match(cleaned):
        raise InvalidValueObjectError(f"Invalid article_number: {article_number!r}")
    return cleaned


def _ensure_exact_date(val: object, field_name: str) -> date:
    if isinstance(val, datetime) or not isinstance(val, date):
        raise InvalidValueObjectError(
            f"{field_name} must be a datetime.date instance (not datetime or {type(val).__name__})"
        )
    return val


@dataclass(frozen=True)
class EffectiveRange:
    """Half-open temporal validity interval [effective_from, effective_to).

    `effective_to=None` represents open-ended validity [effective_from, +infinity).
    """

    effective_from: date
    effective_to: Optional[date] = None

    def __post_init__(self) -> None:
        _ensure_exact_date(self.effective_from, "effective_from")
        if self.effective_to is not None:
            _ensure_exact_date(self.effective_to, "effective_to")
            if self.effective_to <= self.effective_from:
                raise InvalidValueObjectError(
                    f"Half-open EffectiveRange requires effective_to ({self.effective_to}) "
                    f"> effective_from ({self.effective_from})"
                )

    def contains(self, as_of: date) -> bool:
        _ensure_exact_date(as_of, "as_of")
        if as_of < self.effective_from:
            return False
        if self.effective_to is not None and as_of >= self.effective_to:
            return False
        return True

    def overlaps(self, other: "EffectiveRange") -> bool:
        """True iff [self.from, self.to) and [other.from, other.to) share at least one day."""
        self_starts_before_other_ends = (
            other.effective_to is None or self.effective_from < other.effective_to
        )
        other_starts_before_self_ends = (
            self.effective_to is None or other.effective_from < self.effective_to
        )
        return self_starts_before_other_ends and other_starts_before_self_ends

    def close_at(self, end_date: date) -> "EffectiveRange":
        """Return a new EffectiveRange closed at `end_date`."""
        _ensure_exact_date(end_date, "end_date")
        if end_date <= self.effective_from:
            raise InvalidValueObjectError(
                f"Cannot close range starting {self.effective_from} at {end_date} (must be > effective_from)"
            )
        if self.effective_to is not None and end_date > self.effective_to:
            raise InvalidValueObjectError(
                f"Cannot extend already-closed range [{self.effective_from}, {self.effective_to}) to {end_date}"
            )
        return EffectiveRange(effective_from=self.effective_from, effective_to=end_date)


@dataclass(frozen=True)
class ContentHash:
    """Validated SHA-256 content digest for tamper-evident article & law integrity."""

    value: str

    def __post_init__(self) -> None:
        normalized = (self.value or "").strip().lower()
        validate_sha256_hex(normalized, field_name="ContentHash")
        object.__setattr__(self, "value", normalized)

    @classmethod
    def for_article(
        cls,
        *,
        law_id: str,
        article_number: str,
        version: int,
        text_ar: str,
        text_en: Optional[str] = None,
    ) -> "ContentHash":
        digest = compute_content_hash(
            {
                "law_id": CanonicalLawId(law_id).value,
                "article_number": normalize_article_number(article_number),
                "version": int(version),
                "text_ar": text_ar.strip(),
                "text_en": (text_en or "").strip(),
            }
        )
        return cls(digest)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class CitationRef:
    """Structured legal citation or Module B `legal_basis` anchor into Module A."""

    law_id: str
    article_number: Optional[str] = None
    pinned_version: Optional[int] = None
    relation: str = "IMPLEMENTS"

    def __post_init__(self) -> None:
        cid = CanonicalLawId(self.law_id).value
        object.__setattr__(self, "law_id", cid)
        if self.article_number is not None:
            object.__setattr__(self, "article_number", normalize_article_number(self.article_number))
        if self.pinned_version is not None:
            if not isinstance(self.pinned_version, int) or self.pinned_version < 1:
                raise InvalidValueObjectError("pinned_version must be a positive integer")
        rel = (self.relation or "IMPLEMENTS").strip().upper()
        if rel not in ("IMPLEMENTS", "REFERS_TO"):
            raise InvalidValueObjectError(f"Unsupported citation relation: {self.relation!r}")
        object.__setattr__(self, "relation", rel)


@dataclass(frozen=True)
class RepealNotice:
    """A law is recorded as in force, but unconfirmed evidence says it may have been repealed."""

    possible_repealing_law_ids: tuple[str, ...] = ()
    source_says_not_in_force: bool = False


@dataclass(frozen=True)
class ImpactCheckResult:
    """Result of evaluating a downstream citation / Entity Admin Decree anchor against Module A."""

    citation: CitationRef
    status: ImpactStatus
    needs_legal_review: bool
    as_of_date: date
    current_law_status: Optional[LawStatus] = None
    current_article_status: Optional[ArticleStatus] = None
    current_article_version: Optional[int] = None
    affecting_law_id: Optional[str] = None
    effective_change_date: Optional[date] = None
    detail: str = ""
    repeal_notice: Optional[RepealNotice] = None
