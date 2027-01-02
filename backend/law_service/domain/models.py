"""Core DDD entities and aggregate root (`Law`, `ArticleVersion`, `SuspensionWindow`)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Iterable, Optional, Sequence

from law_service.domain.errors import (
    ArticleNotFoundError,
    InvalidStateTransitionError,
    InvalidValueObjectError,
    TemporalOverlapError,
)
from law_service.domain.events import LifecycleEventType, PendingLifecycleEvent
from law_service.domain.state_machine import (
    next_article_status,
    next_law_status,
)
from law_service.domain.value_objects import (
    ArticleAction,
    ArticleStatus,
    AuthorityRank,
    CanonicalLawId,
    CitationRef,
    ClearanceLevel,
    ContentHash,
    EffectiveRange,
    ImpactCheckResult,
    ImpactStatus,
    InstrumentType,
    LawAction,
    LawStatus,
    TextStatus,
    normalize_article_number,
)

_LEADING_INT_RE = re.compile(r"^(\d+)(.*)$")


def article_natural_sort_key(article_number: str) -> tuple[int, int, str]:
    """Sort numeric articles naturally ('2' before '10', '14' before '14-bis')."""
    m = _LEADING_INT_RE.match(article_number.strip())
    if m:
        return (0, int(m.group(1)), m.group(2).strip().lower())
    return (1, 0, article_number.strip().lower())


@dataclass(frozen=True)
class SuspensionWindow:
    """Recorded suspension interval on a Law aggregate for exact historical `as_of` status."""

    effective_range: EffectiveRange
    acting_law_id: str
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "acting_law_id", CanonicalLawId(self.acting_law_id).value)


@dataclass(frozen=True)
class ArticleVersion:
    """Immutable versioned entity representing a single article's state over `[effective_from, effective_to)`."""

    law_id: str
    article_number: str
    version: int
    text_ar: str
    effective_range: EffectiveRange
    status: ArticleStatus
    enacted_by_law_id: str
    text_en: Optional[str] = None
    title_ar: Optional[str] = None
    title_en: Optional[str] = None
    superseded_by_law_id: Optional[str] = None
    amendment_note: Optional[str] = None
    content_hash: Optional[ContentHash] = None

    def __post_init__(self) -> None:
        norm_law = CanonicalLawId(self.law_id).value
        norm_art = normalize_article_number(self.article_number)
        if not isinstance(self.version, int) or self.version < 1:
            raise InvalidValueObjectError(f"ArticleVersion.version must be >= 1; got {self.version!r}")
        if not isinstance(self.text_ar, str) or not self.text_ar.strip():
            raise InvalidValueObjectError("ArticleVersion.text_ar (primary Arabic text) cannot be empty")
        norm_enacted = CanonicalLawId(self.enacted_by_law_id).value
        norm_superseded = (
            CanonicalLawId(self.superseded_by_law_id).value
            if self.superseded_by_law_id is not None
            else None
        )
        computed_hash = ContentHash.for_article(
            law_id=norm_law,
            article_number=norm_art,
            version=self.version,
            text_ar=self.text_ar,
            text_en=self.text_en,
        )
        if self.content_hash is not None and self.content_hash != computed_hash:
            raise InvalidValueObjectError(
                f"ArticleVersion content_hash mismatch for {norm_law} Art.{norm_art} v{self.version}"
            )

        object.__setattr__(self, "law_id", norm_law)
        object.__setattr__(self, "article_number", norm_art)
        object.__setattr__(self, "text_ar", self.text_ar.strip())
        if self.text_en is not None:
            object.__setattr__(self, "text_en", self.text_en.strip() or None)
        object.__setattr__(self, "enacted_by_law_id", norm_enacted)
        object.__setattr__(self, "superseded_by_law_id", norm_superseded)
        object.__setattr__(self, "content_hash", computed_hash)

    def is_effective_on(self, as_of: date) -> bool:
        """True iff this version was legally in force on `as_of`."""
        if self.status == ArticleStatus.DRAFT:
            return False
        return self.effective_range.contains(as_of)


def validate_non_overlapping_versions(versions: Sequence[ArticleVersion]) -> None:
    """Ensure half-open `[effective_from, effective_to)` intervals for one article never overlap."""
    non_draft = [v for v in versions if v.status != ArticleStatus.DRAFT]
    ordered = sorted(non_draft, key=lambda v: (v.effective_range.effective_from, v.version))
    for idx in range(1, len(ordered)):
        prev_v = ordered[idx - 1]
        curr_v = ordered[idx]
        if prev_v.effective_range.overlaps(curr_v.effective_range):
            raise TemporalOverlapError(
                f"Temporal overlap on {curr_v.law_id} Article {curr_v.article_number}: "
                f"v{prev_v.version} [{prev_v.effective_range.effective_from}, {prev_v.effective_range.effective_to}) "
                f"overlaps v{curr_v.version} [{curr_v.effective_range.effective_from}, {curr_v.effective_range.effective_to})"
            )


@dataclass
class Law:
    """Aggregate Root representing a national legislative or executive instrument in Module A.

    Guards all lifecycle transitions, norm-hierarchy constraints, article-level temporal non-overlap,
    and point-in-time (`as_of_date`) legal reconstruction.
    """

    id: CanonicalLawId
    law_number: str
    title_ar: str
    year: int
    instrument_type: InstrumentType
    issuing_authority: str
    status: LawStatus
    effective_range: EffectiveRange
    title_en: Optional[str] = None
    authority_rank: Optional[AuthorityRank] = None
    domains: tuple[str, ...] = ("general",)
    implementing_entities: tuple[str, ...] = ()
    clearance_level: ClearanceLevel = ClearanceLevel.PUBLIC
    summary_ar: Optional[str] = None
    summary_en: Optional[str] = None
    keywords: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    superseded_by_law_id: Optional[str] = None
    suspensions: tuple[SuspensionWindow, ...] = ()
    version: int = 1
    _articles: dict[str, list[ArticleVersion]] = field(default_factory=dict, repr=False)
    _pending_events: list[PendingLifecycleEvent] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.id, str):
            self.id = CanonicalLawId(self.id)
        if not self.law_number or not self.law_number.strip():
            raise InvalidValueObjectError("Law.law_number cannot be empty")
        self.law_number = self.law_number.strip()
        if not self.title_ar or not self.title_ar.strip():
            raise InvalidValueObjectError("Law.title_ar cannot be empty")
        self.title_ar = self.title_ar.strip()
        if not isinstance(self.year, int) or not (1900 <= self.year <= 2100):
            raise InvalidValueObjectError(f"Law.year must be in 1900..2100; got {self.year!r}")
        if not self.issuing_authority or not self.issuing_authority.strip():
            raise InvalidValueObjectError("Law.issuing_authority cannot be empty")
        self.issuing_authority = self.issuing_authority.strip()

        expected_rank = self.instrument_type.authority_rank
        if self.authority_rank is None:
            self.authority_rank = expected_rank
        elif self.authority_rank != expected_rank:
            raise InvalidValueObjectError(
                f"AuthorityRank {self.authority_rank} does not match InstrumentType "
                f"{self.instrument_type.value} (expected {expected_rank})"
            )

        self.domains = tuple(
            dict.fromkeys(d.strip().lower() for d in self.domains if d and d.strip())
        ) or ("general",)
        self.implementing_entities = tuple(
            sorted({e.strip().lower() for e in self.implementing_entities if e and e.strip()})
        )
        self.keywords = tuple(
            dict.fromkeys(k.strip() for k in self.keywords if k and k.strip())
        )
        self.aliases = tuple(
            dict.fromkeys(a.strip() for a in self.aliases if a and a.strip())
        )
        if self.superseded_by_law_id is not None:
            self.superseded_by_law_id = CanonicalLawId(self.superseded_by_law_id).value
        if self.version < 1:
            raise InvalidValueObjectError("Law.version must be >= 1")

        for art_num, versions in list(self._articles.items()):
            validate_non_overlapping_versions(versions)
            self._articles[art_num] = sorted(versions, key=lambda v: v.version)

    # ── Factory & Reconstruction ─────────────────────────────────────────────

    @classmethod
    def enact_or_draft(
        cls,
        *,
        law_id: str,
        law_number: str,
        title_ar: str,
        year: int,
        instrument_type: InstrumentType,
        issuing_authority: str,
        effective_from: date,
        effective_to: Optional[date] = None,
        initial_status: LawStatus = LawStatus.DRAFT,
        articles: Sequence[ArticleVersion] = (),
        actor_id: str,
        occurred_at: datetime,
        title_en: Optional[str] = None,
        domains: Sequence[str] = ("general",),
        implementing_entities: Sequence[str] = (),
        clearance_level: ClearanceLevel = ClearanceLevel.PUBLIC,
        summary_ar: Optional[str] = None,
        summary_en: Optional[str] = None,
        keywords: Sequence[str] = (),
        aliases: Sequence[str] = (),
        reason: str = "Initial registration",
    ) -> "Law":
        if initial_status not in (LawStatus.DRAFT, LawStatus.SCHEDULED, LawStatus.ACTIVE):
            raise InvalidStateTransitionError(
                f"New Law must start in DRAFT, SCHEDULED, or ACTIVE; got '{initial_status.value}'"
            )
        cid = CanonicalLawId(law_id)
        grouped: dict[str, list[ArticleVersion]] = {}
        for art in articles:
            if art.law_id != cid.value:
                raise InvalidValueObjectError(
                    f"ArticleVersion.law_id {art.law_id} does not match Law.id {cid.value}"
                )
            grouped.setdefault(art.article_number, []).append(art)

        law = cls(
            id=cid,
            law_number=law_number,
            title_ar=title_ar,
            title_en=title_en,
            year=year,
            instrument_type=instrument_type,
            issuing_authority=issuing_authority,
            status=initial_status,
            effective_range=EffectiveRange(effective_from=effective_from, effective_to=effective_to),
            domains=tuple(domains),
            implementing_entities=tuple(implementing_entities),
            clearance_level=clearance_level,
            summary_ar=summary_ar,
            summary_en=summary_en,
            keywords=tuple(keywords),
            aliases=tuple(aliases),
            _articles=grouped,
        )
        article_hashes = law.article_hashes_snapshot()
        law._record_event(
            event_type=LifecycleEventType.LAW_CREATED,
            occurred_at=occurred_at,
            effective_date=effective_from,
            actor_id=actor_id,
            from_status=None,
            to_status=initial_status.value,
            reason=reason,
            metadata={"article_hashes": article_hashes} if article_hashes else {},
        )
        return law

    @classmethod
    def rehydrate(
        cls,
        *,
        law_id: str,
        law_number: str,
        title_ar: str,
        year: int,
        instrument_type: InstrumentType,
        issuing_authority: str,
        status: LawStatus,
        effective_range: EffectiveRange,
        articles: Iterable[ArticleVersion] = (),
        title_en: Optional[str] = None,
        domains: Sequence[str] = ("general",),
        implementing_entities: Sequence[str] = (),
        clearance_level: ClearanceLevel = ClearanceLevel.PUBLIC,
        summary_ar: Optional[str] = None,
        summary_en: Optional[str] = None,
        keywords: Sequence[str] = (),
        aliases: Sequence[str] = (),
        superseded_by_law_id: Optional[str] = None,
        suspensions: Sequence[SuspensionWindow] = (),
        version: int = 1,
    ) -> "Law":
        """Reconstruct a persisted Law aggregate from storage without emitting new events."""
        cid = CanonicalLawId(law_id)
        grouped: dict[str, list[ArticleVersion]] = {}
        for art in articles:
            grouped.setdefault(art.article_number, []).append(art)
        return cls(
            id=cid,
            law_number=law_number,
            title_ar=title_ar,
            title_en=title_en,
            year=year,
            instrument_type=instrument_type,
            issuing_authority=issuing_authority,
            status=status,
            effective_range=effective_range,
            domains=tuple(domains),
            implementing_entities=tuple(implementing_entities),
            clearance_level=clearance_level,
            summary_ar=summary_ar,
            summary_en=summary_en,
            keywords=tuple(keywords),
            aliases=tuple(aliases),
            superseded_by_law_id=superseded_by_law_id,
            suspensions=tuple(suspensions),
            version=version,
            _articles=grouped,
        )

    # ── Pending Event Buffer ─────────────────────────────────────────────────

    def pull_pending_events(self) -> list[PendingLifecycleEvent]:
        events = list(self._pending_events)
        self._pending_events.clear()
        return events

    def _record_event(
        self,
        *,
        event_type: LifecycleEventType,
        occurred_at: datetime,
        effective_date: date,
        actor_id: str,
        from_status: Optional[str],
        to_status: str,
        acting_law_id: Optional[str] = None,
        article_number: Optional[str] = None,
        article_version: Optional[int] = None,
        reason: str = "",
        metadata: Optional[dict] = None,
    ) -> None:
        self._pending_events.append(
            PendingLifecycleEvent(
                law_id=self.id.value,
                event_type=event_type,
                occurred_at=occurred_at,
                effective_date=effective_date,
                actor_id=actor_id,
                from_status=from_status,
                to_status=to_status,
                acting_law_id=acting_law_id,
                article_number=article_number,
                article_version=article_version,
                implementing_entities=self.implementing_entities,
                reason=reason,
                metadata=metadata or {},
            )
        )

    # ── Helpers ──────────────────────────────────────────────────────────────

    @property
    def has_amendments(self) -> bool:
        for versions in self._articles.values():
            for v in versions:
                if v.version > 1 or v.enacted_by_law_id != self.id.value:
                    return True
                if v.status == ArticleStatus.CANCELLED and v.superseded_by_law_id:
                    return True
        return False

    def article_hashes_snapshot(self) -> dict[str, dict[str, str]]:
        """Deterministic mapping `{article_number: {str(version): content_hash}}` for ledger auditing."""
        snapshot: dict[str, dict[str, str]] = {}
        for art_num in sorted(self._articles.keys(), key=article_natural_sort_key):
            ver_map: dict[str, str] = {}
            for v in sorted(self._articles[art_num], key=lambda item: item.version):
                if v.content_hash is not None:
                    ver_map[str(v.version)] = str(v.content_hash)
            if ver_map:
                snapshot[art_num] = ver_map
        return snapshot

    @property
    def text_status(self) -> TextStatus:
        """Disclose missing body text, OCR scans, doubtful scans, and unsplit laws."""
        kws = set(self.keywords)
        if "missing_body" in kws or not self._articles:
            return TextStatus.MISSING_BODY
        if "scan_text_doubtful" in kws:
            return TextStatus.OCR_DOUBTFUL
        if "text_from_scan" in kws:
            return TextStatus.OCR_SCAN
        if "unsplit" in kws:
            return TextStatus.FULL_UNSPLIT
        return TextStatus.FULL_SPLIT

    # ── Lifecycle Commands ───────────────────────────────────────────────────

    def add_draft_article(
        self,
        *,
        article_number: str,
        text_ar: str,
        text_en: Optional[str] = None,
        title_ar: Optional[str] = None,
        title_en: Optional[str] = None,
    ) -> ArticleVersion:
        """Attach an initial v1 article while the Law is still in DRAFT."""
        if self.status != LawStatus.DRAFT:
            raise InvalidStateTransitionError(
                f"Cannot add draft article when Law is '{self.status.value}'; use amend_article instead"
            )
        norm_num = normalize_article_number(article_number)
        if norm_num in self._articles:
            raise InvalidValueObjectError(f"Article {norm_num} already exists on draft {self.id.value}")
        art = ArticleVersion(
            law_id=self.id.value,
            article_number=norm_num,
            version=1,
            title_ar=title_ar,
            title_en=title_en,
            text_ar=text_ar,
            text_en=text_en,
            status=ArticleStatus.DRAFT,
            effective_range=self.effective_range,
            enacted_by_law_id=self.id.value,
        )
        self._articles[norm_num] = [art]
        self.version += 1
        return art

    def schedule(
        self,
        *,
        effective_from: date,
        actor_id: str,
        occurred_at: datetime,
        reason: str = "Enacted and scheduled for future entry into force",
    ) -> None:
        prev = self.status
        new_status = next_law_status(self.status, LawAction.SCHEDULE)
        new_range = EffectiveRange(effective_from=effective_from, effective_to=None)
        for art_num, versions in self._articles.items():
            updated: list[ArticleVersion] = []
            for v in versions:
                if v.status == ArticleStatus.DRAFT:
                    art_st = next_article_status(v.status, ArticleAction.SCHEDULE)
                    updated.append(replace(v, status=art_st, effective_range=new_range))
                else:
                    updated.append(v)
            self._articles[art_num] = updated

        self.effective_range = new_range
        self.status = new_status
        self.version += 1
        article_hashes = self.article_hashes_snapshot()
        self._record_event(
            event_type=LifecycleEventType.LAW_SCHEDULED,
            occurred_at=occurred_at,
            effective_date=effective_from,
            actor_id=actor_id,
            from_status=prev.value,
            to_status=new_status.value,
            reason=reason,
            metadata={"article_hashes": article_hashes} if article_hashes else {},
        )

    def activate(
        self,
        *,
        actor_id: str,
        occurred_at: datetime,
        effective_from: Optional[date] = None,
        reason: str = "Entered into force",
    ) -> None:
        prev = self.status
        new_status = next_law_status(self.status, LawAction.ACTIVATE)
        eff_date = effective_from or self.effective_range.effective_from
        new_range = EffectiveRange(effective_from=eff_date, effective_to=None)

        for art_num, versions in self._articles.items():
            updated: list[ArticleVersion] = []
            for v in versions:
                if v.status in (ArticleStatus.DRAFT, ArticleStatus.SCHEDULED):
                    art_st = next_article_status(v.status, ArticleAction.ACTIVATE)
                    updated.append(replace(v, status=art_st, effective_range=new_range))
                else:
                    updated.append(v)
            validate_non_overlapping_versions(updated)
            self._articles[art_num] = updated

        self.effective_range = new_range
        self.status = new_status
        self.version += 1
        article_hashes = self.article_hashes_snapshot()
        self._record_event(
            event_type=LifecycleEventType.LAW_ACTIVATED,
            occurred_at=occurred_at,
            effective_date=eff_date,
            actor_id=actor_id,
            from_status=prev.value,
            to_status=new_status.value,
            reason=reason,
            metadata={"article_hashes": article_hashes} if article_hashes else {},
        )

    def amend_article(
        self,
        *,
        article_number: str,
        new_text_ar: str,
        amending_law_id: str,
        amending_instrument: InstrumentType,
        effective_date: date,
        actor_id: str,
        occurred_at: datetime,
        new_text_en: Optional[str] = None,
        title_ar: Optional[str] = None,
        title_en: Optional[str] = None,
        amendment_note: Optional[str] = None,
    ) -> ArticleVersion:
        """Amend an existing article (closing prior version at `effective_date`) or add a new article."""
        prev_law_status = self.status
        new_law_status = next_law_status(
            self.status,
            LawAction.AMEND,
            has_amendments=True,
            target_law_id=self.id.value,
            target_instrument=self.instrument_type,
            acting_law_id=amending_law_id,
            acting_instrument=amending_instrument,
        )
        if effective_date < self.effective_range.effective_from:
            raise InvalidValueObjectError(
                f"Amendment effective_date ({effective_date}) cannot precede Law effective_from "
                f"({self.effective_range.effective_from})"
            )

        norm_num = normalize_article_number(article_number)
        norm_amending_id = CanonicalLawId(amending_law_id).value
        existing_versions = list(self._articles.get(norm_num, ()))

        updated_versions: list[ArticleVersion] = []
        next_ver_num = 1

        if existing_versions:
            next_ver_num = max(v.version for v in existing_versions) + 1
            for v in existing_versions:
                if v.status == ArticleStatus.ACTIVE and v.effective_range.effective_to is None:
                    if effective_date <= v.effective_range.effective_from:
                        raise TemporalOverlapError(
                            f"Amendment effective_date ({effective_date}) must be strictly after "
                            f"prior active version start ({v.effective_range.effective_from}) "
                            f"on {self.id.value} Art.{norm_num}"
                        )
                    closed_range = v.effective_range.close_at(effective_date)
                    replaced_st = next_article_status(v.status, ArticleAction.REPLACE)
                    updated_versions.append(
                        replace(
                            v,
                            status=replaced_st,
                            effective_range=closed_range,
                            superseded_by_law_id=norm_amending_id,
                        )
                    )
                else:
                    updated_versions.append(v)

        new_version = ArticleVersion(
            law_id=self.id.value,
            article_number=norm_num,
            version=next_ver_num,
            title_ar=title_ar,
            title_en=title_en,
            text_ar=new_text_ar,
            text_en=new_text_en,
            status=ArticleStatus.ACTIVE,
            effective_range=EffectiveRange(effective_from=effective_date, effective_to=None),
            enacted_by_law_id=norm_amending_id,
            amendment_note=amendment_note,
        )
        updated_versions.append(new_version)
        validate_non_overlapping_versions(updated_versions)

        self._articles[norm_num] = sorted(updated_versions, key=lambda v: v.version)
        self.status = new_law_status
        self.version += 1

        self._record_event(
            event_type=LifecycleEventType.LAW_AMENDED,
            occurred_at=occurred_at,
            effective_date=effective_date,
            actor_id=actor_id,
            from_status=prev_law_status.value,
            to_status=new_law_status.value,
            acting_law_id=norm_amending_id,
            article_number=norm_num,
            article_version=next_ver_num,
            reason=amendment_note or f"Article {norm_num} amended by {norm_amending_id}",
            metadata={"content_hash": str(new_version.content_hash)},
        )
        return new_version

    def repeal_article(
        self,
        *,
        article_number: str,
        repealing_law_id: str,
        repealing_instrument: InstrumentType,
        effective_date: date,
        actor_id: str,
        occurred_at: datetime,
        reason: str = "",
    ) -> ArticleVersion:
        """Repeal a single article outright without replacement text; Law transitions to MODIFIED."""
        prev_law_status = self.status
        new_law_status = next_law_status(
            self.status,
            LawAction.AMEND,
            has_amendments=True,
            target_law_id=self.id.value,
            target_instrument=self.instrument_type,
            acting_law_id=repealing_law_id,
            acting_instrument=repealing_instrument,
        )
        norm_num = normalize_article_number(article_number)
        norm_repealing_id = CanonicalLawId(repealing_law_id).value
        existing_versions = list(self._articles.get(norm_num, ()))
        if not existing_versions:
            raise ArticleNotFoundError(f"Article {norm_num} not found on {self.id.value}")

        cancelled_article: Optional[ArticleVersion] = None
        updated_versions: list[ArticleVersion] = []
        for v in existing_versions:
            if v.status == ArticleStatus.ACTIVE and v.effective_range.effective_to is None:
                closed_range = v.effective_range.close_at(effective_date)
                canc_st = next_article_status(v.status, ArticleAction.CANCEL)
                cancelled_article = replace(
                    v,
                    status=canc_st,
                    effective_range=closed_range,
                    superseded_by_law_id=norm_repealing_id,
                )
                updated_versions.append(cancelled_article)
            else:
                updated_versions.append(v)

        if cancelled_article is None:
            raise InvalidStateTransitionError(
                f"No active open-ended version of Article {norm_num} on {self.id.value} to repeal"
            )

        self._articles[norm_num] = updated_versions
        self.status = new_law_status
        self.version += 1
        self._record_event(
            event_type=LifecycleEventType.ARTICLE_STATUS_CHANGED,
            occurred_at=occurred_at,
            effective_date=effective_date,
            actor_id=actor_id,
            from_status=ArticleStatus.ACTIVE.value,
            to_status=ArticleStatus.CANCELLED.value,
            acting_law_id=norm_repealing_id,
            article_number=norm_num,
            article_version=cancelled_article.version,
            reason=reason or f"Article {norm_num} repealed by {norm_repealing_id}",
        )
        return cancelled_article

    def suspend(
        self,
        *,
        acting_law_id: str,
        acting_instrument: InstrumentType,
        effective_from: date,
        actor_id: str,
        occurred_at: datetime,
        effective_to: Optional[date] = None,
        reason: str = "",
    ) -> None:
        prev = self.status
        new_status = next_law_status(
            self.status,
            LawAction.SUSPEND,
            has_amendments=self.has_amendments,
            target_law_id=self.id.value,
            target_instrument=self.instrument_type,
            acting_law_id=acting_law_id,
            acting_instrument=acting_instrument,
        )
        norm_acting = CanonicalLawId(acting_law_id).value
        window = SuspensionWindow(
            effective_range=EffectiveRange(effective_from=effective_from, effective_to=effective_to),
            acting_law_id=norm_acting,
            reason=reason,
        )
        self.suspensions = (*self.suspensions, window)
        self.status = new_status
        self.version += 1
        self._record_event(
            event_type=LifecycleEventType.LAW_SUSPENDED,
            occurred_at=occurred_at,
            effective_date=effective_from,
            actor_id=actor_id,
            from_status=prev.value,
            to_status=new_status.value,
            acting_law_id=norm_acting,
            reason=reason or f"Suspended by {norm_acting}",
        )

    def resume(
        self,
        *,
        acting_law_id: str,
        acting_instrument: InstrumentType,
        resume_date: date,
        actor_id: str,
        occurred_at: datetime,
        reason: str = "",
    ) -> None:
        prev = self.status
        new_status = next_law_status(
            self.status,
            LawAction.RESUME,
            has_amendments=self.has_amendments,
            target_law_id=self.id.value,
            target_instrument=self.instrument_type,
            acting_law_id=acting_law_id,
            acting_instrument=acting_instrument,
        )
        norm_acting = CanonicalLawId(acting_law_id).value
        closed_suspensions: list[SuspensionWindow] = []
        for win in self.suspensions:
            if win.effective_range.effective_to is None:
                closed_suspensions.append(
                    SuspensionWindow(
                        effective_range=win.effective_range.close_at(resume_date),
                        acting_law_id=win.acting_law_id,
                        reason=win.reason,
                    )
                )
            else:
                closed_suspensions.append(win)

        self.suspensions = tuple(closed_suspensions)
        self.status = new_status
        self.version += 1
        self._record_event(
            event_type=LifecycleEventType.LAW_RESUMED,
            occurred_at=occurred_at,
            effective_date=resume_date,
            actor_id=actor_id,
            from_status=prev.value,
            to_status=new_status.value,
            acting_law_id=norm_acting,
            reason=reason or f"Resumed by {norm_acting}",
        )

    def cancel(
        self,
        *,
        effective_date: date,
        actor_id: str,
        occurred_at: datetime,
        repealing_law_id: Optional[str] = None,
        repealing_instrument: Optional[InstrumentType] = None,
        reason: str = "",
    ) -> None:
        """Repeal an enacted law (requires `repealing_law_id` & `repealing_instrument`) or withdraw a future SCHEDULED non-constitutional law."""
        prev = self.status
        withdrawn_before_start = (
            prev == LawStatus.SCHEDULED
            and effective_date <= self.effective_range.effective_from
        )
        requires_acting = (
            True
            if self.instrument_type == InstrumentType.CONSTITUTION
            else not withdrawn_before_start
        )
        new_status = next_law_status(
            self.status,
            LawAction.CANCEL,
            has_amendments=self.has_amendments,
            target_law_id=self.id.value,
            target_instrument=self.instrument_type,
            acting_law_id=repealing_law_id,
            acting_instrument=repealing_instrument,
            require_acting_law=requires_acting,
        )
        norm_repealing = (
            CanonicalLawId(repealing_law_id).value if repealing_law_id is not None else None
        )
        if not withdrawn_before_start:
            self.effective_range = self.effective_range.close_at(effective_date)
            for art_num, versions in self._articles.items():
                updated: list[ArticleVersion] = []
                for v in versions:
                    if v.status in (
                        ArticleStatus.ACTIVE,
                        ArticleStatus.SUSPENDED,
                        ArticleStatus.SCHEDULED,
                    ) and (
                        v.effective_range.effective_to is None
                        or v.effective_range.effective_to > effective_date
                    ):
                        updated.append(
                            replace(
                                v,
                                status=ArticleStatus.CANCELLED,
                                effective_range=v.effective_range.close_at(effective_date),
                                superseded_by_law_id=norm_repealing,
                            )
                        )
                    else:
                        updated.append(v)
                self._articles[art_num] = updated

        self.superseded_by_law_id = norm_repealing
        self.status = new_status
        self.version += 1
        self._record_event(
            event_type=LifecycleEventType.LAW_CANCELLED,
            occurred_at=occurred_at,
            effective_date=effective_date,
            actor_id=actor_id,
            from_status=prev.value,
            to_status=new_status.value,
            acting_law_id=norm_repealing,
            reason=reason or "Law repealed/cancelled",
        )

    def replace(
        self,
        *,
        superseding_law_id: str,
        superseding_instrument: InstrumentType,
        effective_date: date,
        actor_id: str,
        occurred_at: datetime,
        reason: str = "",
    ) -> None:
        """Mark whole law superseded (`REPLACED`) by a new Law or Legislative Decree."""
        prev = self.status
        new_status = next_law_status(
            self.status,
            LawAction.REPLACE,
            has_amendments=self.has_amendments,
            target_law_id=self.id.value,
            target_instrument=self.instrument_type,
            acting_law_id=superseding_law_id,
            acting_instrument=superseding_instrument,
        )
        norm_superseding = CanonicalLawId(superseding_law_id).value
        self.effective_range = self.effective_range.close_at(effective_date)
        for art_num, versions in self._articles.items():
            updated: list[ArticleVersion] = []
            for v in versions:
                if v.status in (ArticleStatus.ACTIVE, ArticleStatus.SUSPENDED) and (
                    v.effective_range.effective_to is None
                    or v.effective_range.effective_to > effective_date
                ):
                    updated.append(
                        replace(
                            v,
                            status=ArticleStatus.REPLACED,
                            effective_range=v.effective_range.close_at(effective_date),
                            superseded_by_law_id=norm_superseding,
                        )
                    )
                else:
                    updated.append(v)
            self._articles[art_num] = updated

        self.superseded_by_law_id = norm_superseding
        self.status = new_status
        self.version += 1
        self._record_event(
            event_type=LifecycleEventType.LAW_REPLACED,
            occurred_at=occurred_at,
            effective_date=effective_date,
            actor_id=actor_id,
            from_status=prev.value,
            to_status=new_status.value,
            acting_law_id=norm_superseding,
            reason=reason or f"Superseded by {norm_superseding}",
        )

    # ── Point-in-Time (`as_of_date`) Queries ─────────────────────────────────

    def status_as_of(self, as_of: date) -> LawStatus:
        """Reconstruct the exact legal status of this Law on `as_of`."""
        if self.status == LawStatus.DRAFT:
            return LawStatus.DRAFT
        if self.status == LawStatus.CANCELLED and self.effective_range.effective_to is None:
            # Withdrawn while SCHEDULED before ever taking effect
            return LawStatus.CANCELLED
        if as_of < self.effective_range.effective_from:
            return LawStatus.SCHEDULED
        if self.effective_range.effective_to is not None and as_of >= self.effective_range.effective_to:
            return self.status if self.status in (LawStatus.CANCELLED, LawStatus.REPLACED) else LawStatus.CANCELLED
        for win in self.suspensions:
            if win.effective_range.contains(as_of):
                return LawStatus.SUSPENDED
        # Check if any amendment or single-article repeal had taken effect on or before `as_of`
        for versions in self._articles.values():
            for v in versions:
                if (v.version > 1 or v.enacted_by_law_id != self.id.value) and (
                    v.effective_range.effective_from <= as_of
                ):
                    return LawStatus.MODIFIED
                if (
                    v.status == ArticleStatus.CANCELLED
                    and v.effective_range.effective_to is not None
                    and v.effective_range.effective_to <= as_of
                ):
                    return LawStatus.MODIFIED
        return LawStatus.ACTIVE

    def article_as_of(self, article_number: str, as_of: date) -> Optional[ArticleVersion]:
        """Return the single `ArticleVersion` legally effective on `as_of`, or None."""
        law_st = self.status_as_of(as_of)
        if law_st in (LawStatus.DRAFT, LawStatus.SCHEDULED, LawStatus.CANCELLED, LawStatus.REPLACED):
            return None
        norm_num = normalize_article_number(article_number)
        for v in self._articles.get(norm_num, ()):
            if v.is_effective_on(as_of):
                if law_st == LawStatus.SUSPENDED:
                    return replace(v, status=ArticleStatus.SUSPENDED)
                return replace(v, status=ArticleStatus.ACTIVE) if v.status != ArticleStatus.ACTIVE else v
        return None

    def consolidated_articles_as_of(self, as_of: date) -> list[ArticleVersion]:
        """Return all articles in force on `as_of` in natural article order."""
        law_st = self.status_as_of(as_of)
        if law_st in (LawStatus.DRAFT, LawStatus.SCHEDULED, LawStatus.CANCELLED, LawStatus.REPLACED):
            return []
        active: list[ArticleVersion] = []
        for art_num in sorted(self._articles.keys(), key=article_natural_sort_key):
            art = self.article_as_of(art_num, as_of)
            if art is not None:
                active.append(art)
        return active

    def article_history(self, article_number: str) -> tuple[ArticleVersion, ...]:
        norm_num = normalize_article_number(article_number)
        return tuple(self._articles.get(norm_num, ()))

    def all_article_versions(self) -> list[ArticleVersion]:
        out: list[ArticleVersion] = []
        for art_num in sorted(self._articles.keys(), key=article_natural_sort_key):
            out.extend(self._articles[art_num])
        return out

    def _citation_text_warning(self, article_number: Optional[str] = None) -> Optional[str]:
        """Return a warning when the recorded text cannot confirm wording without checking the Gazette."""
        kws = set(self.keywords)
        if self.text_status == TextStatus.MISSING_BODY:
            return (
                f"Missing text: law {self.id.value} has no recorded body text; "
                "verify against the Official Gazette."
            )
        if self.text_status == TextStatus.OCR_DOUBTFUL:
            return (
                f"Doubtful scan text: recorded text of {self.id.value} may contain OCR errors; "
                "verify against the Official Gazette."
            )
        if article_number is not None and f"quoted_article:{article_number}" in kws:
            return (
                f"Article {article_number} of {self.id.value} quotes text modifying another law; "
                "verify the target law."
            )
        if (article_number is None and "broken_letters" in kws) or (
            article_number is not None
            and (
                f"broken_letters_article:{article_number}" in kws
                or ("broken_letters" in kws and "unsplit" in kws)
            )
        ):
            return f"Broken scan characters on {self.id.value}; verify against the Official Gazette."
        return None

    def evaluate_citation_impact(self, ref: CitationRef, as_of: date) -> ImpactCheckResult:
        """Evaluate whether a downstream citation / Entity Admin Decree anchor remains aligned on `as_of`."""
        law_st = self.status_as_of(as_of)

        if law_st in (LawStatus.DRAFT, LawStatus.SCHEDULED):
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.NOT_FOUND,
                needs_legal_review=True,
                as_of_date=as_of,
                current_law_status=law_st,
                detail=f"Law {self.id.value} is '{law_st.value}' on {as_of}",
            )

        if law_st in (LawStatus.CANCELLED, LawStatus.REPLACED):
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.REPEALED_SUPERIOR,
                needs_legal_review=True,
                as_of_date=as_of,
                current_law_status=law_st,
                affecting_law_id=self.superseded_by_law_id,
                effective_change_date=self.effective_range.effective_to,
                detail=f"Law {self.id.value} is '{law_st.value}' as of {as_of}",
            )

        if law_st == LawStatus.SUSPENDED:
            active_win = next(
                (w for w in self.suspensions if w.effective_range.contains(as_of)),
                None,
            )
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.SUSPENDED_SUPERIOR,
                needs_legal_review=True,
                as_of_date=as_of,
                current_law_status=law_st,
                affecting_law_id=active_win.acting_law_id if active_win else None,
                effective_change_date=active_win.effective_range.effective_from if active_win else None,
                detail=f"Law {self.id.value} is suspended on {as_of}",
            )

        # Whole-law citation (no specific article)
        if ref.article_number is None:
            text_warning = self._citation_text_warning(None)
            if ref.pinned_version is not None:
                if law_st == LawStatus.MODIFIED and self.version > ref.pinned_version:
                    return ImpactCheckResult(
                        citation=ref,
                        status=ImpactStatus.AMENDED_SUPERIOR,
                        needs_legal_review=True,
                        as_of_date=as_of,
                        current_law_status=law_st,
                        detail=f"Law {self.id.value} aggregate version advanced from {ref.pinned_version} to {self.version}",
                    )
                return ImpactCheckResult(
                    citation=ref,
                    status=ImpactStatus.ALIGNED,
                    needs_legal_review=text_warning is not None,
                    as_of_date=as_of,
                    current_law_status=law_st,
                    detail=text_warning or "",
                )
            if law_st == LawStatus.MODIFIED:
                return ImpactCheckResult(
                    citation=ref,
                    status=ImpactStatus.AMENDED_SUPERIOR,
                    needs_legal_review=True,
                    as_of_date=as_of,
                    current_law_status=law_st,
                    detail=f"Law {self.id.value} has been amended; review and pin version",
                )
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.ALIGNED,
                needs_legal_review=text_warning is not None,
                as_of_date=as_of,
                current_law_status=law_st,
                detail=text_warning or "",
            )

        # Article-specific citation
        versions = self._articles.get(ref.article_number)
        if not versions:
            if self.text_status == TextStatus.MISSING_BODY:
                missing_detail = (
                    f"Article {ref.article_number} cannot be verified because {self.id.value} "
                    "has no recorded body text; verify against the Official Gazette."
                )
            else:
                missing_detail = f"Article {ref.article_number} does not exist on {self.id.value}"
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.NOT_FOUND,
                needs_legal_review=True,
                as_of_date=as_of,
                current_law_status=law_st,
                detail=missing_detail,
            )

        art_v = self.article_as_of(ref.article_number, as_of)
        if art_v is None:
            repealed_prior = next(
                (
                    v
                    for v in reversed(versions)
                    if v.status == ArticleStatus.CANCELLED
                    and v.effective_range.effective_to is not None
                    and v.effective_range.effective_to <= as_of
                ),
                None,
            )
            if repealed_prior is not None:
                return ImpactCheckResult(
                    citation=ref,
                    status=ImpactStatus.REPEALED_SUPERIOR,
                    needs_legal_review=True,
                    as_of_date=as_of,
                    current_law_status=law_st,
                    current_article_status=ArticleStatus.CANCELLED,
                    current_article_version=repealed_prior.version,
                    affecting_law_id=repealed_prior.superseded_by_law_id,
                    effective_change_date=repealed_prior.effective_range.effective_to,
                    detail=f"Article {ref.article_number} of {self.id.value} was repealed on {repealed_prior.effective_range.effective_to}",
                )
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.NOT_FOUND,
                needs_legal_review=True,
                as_of_date=as_of,
                current_law_status=law_st,
                detail=f"Article {ref.article_number} of {self.id.value} was not active on {as_of}",
            )

        baseline_version = ref.pinned_version if ref.pinned_version is not None else 1
        if art_v.version > baseline_version or (
            ref.pinned_version is None and art_v.enacted_by_law_id != self.id.value
        ):
            return ImpactCheckResult(
                citation=ref,
                status=ImpactStatus.AMENDED_SUPERIOR,
                needs_legal_review=True,
                as_of_date=as_of,
                current_law_status=law_st,
                current_article_status=art_v.status,
                current_article_version=art_v.version,
                affecting_law_id=art_v.enacted_by_law_id,
                effective_change_date=art_v.effective_range.effective_from,
                detail=(
                    f"Article {ref.article_number} of {self.id.value} is at v{art_v.version} "
                    f"(amended by {art_v.enacted_by_law_id} effective {art_v.effective_range.effective_from})"
                ),
            )

        text_warning = self._citation_text_warning(ref.article_number)
        return ImpactCheckResult(
            citation=ref,
            status=ImpactStatus.ALIGNED,
            needs_legal_review=text_warning is not None,
            as_of_date=as_of,
            current_law_status=law_st,
            current_article_status=art_v.status,
            current_article_version=art_v.version,
            detail=text_warning or "",
        )
