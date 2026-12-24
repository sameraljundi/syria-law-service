"""Immutable, SHA-256 hash-chained WORM lifecycle events and chain verifier."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Mapping, Optional, Sequence

from law_service.domain.errors import AuditChainTamperError, InvalidValueObjectError
from law_service.domain.hashing import (
    GENESIS_HASH,
    compute_chained_event_hash,
    validate_sha256_hex,
)
from law_service.domain.value_objects import CanonicalLawId, normalize_article_number


class LifecycleEventType(str, Enum):
    """Canonical lifecycle events recorded in the WORM audit ledger."""

    LAW_CREATED = "law_created"
    LAW_SCHEDULED = "law_scheduled"
    LAW_ACTIVATED = "law_activated"
    LAW_AMENDED = "law_amended"
    LAW_SUSPENDED = "law_suspended"
    LAW_RESUMED = "law_resumed"
    LAW_CANCELLED = "law_cancelled"
    LAW_REPLACED = "law_replaced"
    ARTICLE_VERSION_ADDED = "article_version_added"
    ARTICLE_STATUS_CHANGED = "article_status_changed"


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


@dataclass(frozen=True)
class PendingLifecycleEvent:
    """Unsequenced domain event emitted by a Law aggregate prior to ledger sequencing in UoW."""

    law_id: str
    event_type: LifecycleEventType
    occurred_at: datetime
    effective_date: date
    actor_id: str
    to_status: str
    from_status: Optional[str] = None
    acting_law_id: Optional[str] = None
    article_number: Optional[str] = None
    article_version: Optional[int] = None
    implementing_entities: tuple[str, ...] = ()
    reason: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_sequenced(self, *, seq: int, prev_hash: str) -> "LifecycleEvent":
        return LifecycleEvent.create(
            seq=seq,
            prev_hash=prev_hash,
            event_id=self.event_id,
            law_id=self.law_id,
            event_type=self.event_type,
            # Stored in UTC, so the hash survives a database that changes the offset
            occurred_at=_as_utc(self.occurred_at),
            effective_date=self.effective_date,
            actor_id=self.actor_id,
            from_status=self.from_status,
            to_status=self.to_status,
            acting_law_id=self.acting_law_id,
            article_number=self.article_number,
            article_version=self.article_version,
            implementing_entities=self.implementing_entities,
            reason=self.reason,
            metadata=dict(self.metadata),
        )


@dataclass(frozen=True)
class LifecycleEvent:
    """Hash-chained immutable WORM lifecycle audit event."""

    seq: int
    event_id: str
    law_id: str
    event_type: LifecycleEventType
    occurred_at: datetime
    effective_date: date
    actor_id: str
    from_status: Optional[str]
    to_status: str
    acting_law_id: Optional[str]
    article_number: Optional[str]
    article_version: Optional[int]
    implementing_entities: tuple[str, ...]
    reason: str
    metadata: Mapping[str, Any]
    prev_hash: str
    event_hash: str

    def __post_init__(self) -> None:
        if not isinstance(self.seq, int) or self.seq < 1:
            raise InvalidValueObjectError(f"LifecycleEvent.seq must be >= 1; got {self.seq!r}")
        if not isinstance(self.occurred_at, datetime):
            raise InvalidValueObjectError("LifecycleEvent.occurred_at must be a datetime")
        if isinstance(self.effective_date, datetime) or not isinstance(self.effective_date, date):
            raise InvalidValueObjectError("LifecycleEvent.effective_date must be a date")
        if not self.actor_id or not self.actor_id.strip():
            raise InvalidValueObjectError("LifecycleEvent.actor_id must be non-empty")
        object.__setattr__(self, "law_id", CanonicalLawId(self.law_id).value)
        if self.acting_law_id is not None:
            object.__setattr__(self, "acting_law_id", CanonicalLawId(self.acting_law_id).value)
        if self.article_number is not None:
            object.__setattr__(
                self, "article_number", normalize_article_number(self.article_number)
            )
        object.__setattr__(
            self,
            "implementing_entities",
            tuple(sorted({e.strip().lower() for e in self.implementing_entities if e and e.strip()})),
        )
        validate_sha256_hex(self.prev_hash, field_name="prev_hash")
        validate_sha256_hex(self.event_hash, field_name="event_hash")

    def canonical_payload(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "event_id": self.event_id,
            "law_id": self.law_id,
            "event_type": self.event_type.value,
            "occurred_at": self.occurred_at.isoformat(),
            "effective_date": self.effective_date.isoformat(),
            "actor_id": self.actor_id,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "acting_law_id": self.acting_law_id,
            "article_number": self.article_number,
            "article_version": self.article_version,
            "implementing_entities": list(self.implementing_entities),
            "reason": self.reason,
            "metadata": dict(self.metadata),
        }

    def compute_expected_hash(self) -> str:
        return compute_chained_event_hash(self.canonical_payload(), self.prev_hash)

    @classmethod
    def create(
        cls,
        *,
        seq: int,
        law_id: str,
        event_type: LifecycleEventType,
        occurred_at: datetime,
        effective_date: date,
        actor_id: str,
        to_status: str,
        prev_hash: str = GENESIS_HASH,
        from_status: Optional[str] = None,
        acting_law_id: Optional[str] = None,
        article_number: Optional[str] = None,
        article_version: Optional[int] = None,
        implementing_entities: Sequence[str] = (),
        reason: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
        event_id: Optional[str] = None,
    ) -> "LifecycleEvent":
        eid = event_id or str(uuid.uuid4())
        norm_law_id = CanonicalLawId(law_id).value
        norm_acting = CanonicalLawId(acting_law_id).value if acting_law_id is not None else None
        norm_article = (
            normalize_article_number(article_number) if article_number is not None else None
        )
        norm_entities = tuple(
            sorted({e.strip().lower() for e in implementing_entities if e and e.strip()})
        )
        meta_dict = dict(metadata or {})
        payload = {
            "seq": seq,
            "event_id": eid,
            "law_id": norm_law_id,
            "event_type": event_type.value,
            "occurred_at": occurred_at.isoformat(),
            "effective_date": effective_date.isoformat(),
            "actor_id": actor_id.strip(),
            "from_status": from_status,
            "to_status": to_status,
            "acting_law_id": norm_acting,
            "article_number": norm_article,
            "article_version": article_version,
            "implementing_entities": list(norm_entities),
            "reason": reason,
            "metadata": meta_dict,
        }
        computed_hash = compute_chained_event_hash(payload, prev_hash)
        return cls(
            seq=seq,
            event_id=eid,
            law_id=norm_law_id,
            event_type=event_type,
            occurred_at=occurred_at,
            effective_date=effective_date,
            actor_id=actor_id.strip(),
            from_status=from_status,
            to_status=to_status,
            acting_law_id=norm_acting,
            article_number=norm_article,
            article_version=article_version,
            implementing_entities=norm_entities,
            reason=reason,
            metadata=meta_dict,
            prev_hash=prev_hash,
            event_hash=computed_hash,
        )


def verify_event_chain(
    events: Sequence[LifecycleEvent],
    *,
    expected_start_seq: int = 1,
    expected_start_prev_hash: str = GENESIS_HASH,
) -> bool:
    """Verify monotonic sequence numbers, prev_hash links, and SHA-256 digests of an event slice.

    Raises AuditChainTamperError immediately if any modification, deletion, or insertion occurred.
    """
    validate_sha256_hex(expected_start_prev_hash, field_name="expected_start_prev_hash")
    prev_hash = expected_start_prev_hash
    expected_seq = expected_start_seq

    for event in events:
        if event.seq != expected_seq:
            raise AuditChainTamperError(
                f"Audit ledger sequence gap or reorder: expected seq={expected_seq}, got seq={event.seq}"
            )
        if event.prev_hash != prev_hash:
            raise AuditChainTamperError(
                f"Audit ledger broken prev_hash link at seq={event.seq}: "
                f"expected {prev_hash}, got {event.prev_hash}"
            )
        expected_hash = event.compute_expected_hash()
        if event.event_hash != expected_hash:
            raise AuditChainTamperError(
                f"Audit ledger payload hash mismatch at seq={event.seq}: "
                f"expected {expected_hash}, got {event.event_hash}"
            )
        prev_hash = event.event_hash
        expected_seq += 1

    return True
