"""Compare a new reading of the laws with the accepted record, and describe each difference as an event.

A corrected record is not a legal act: the text of an article is replaced in place, and the event
carries `record_change` in its metadata. The events use the existing event types, because older readers
refuse a log that holds a type they do not know.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from law_service.application.repeal_notice import UNCONFIRMED_LINK_MARKER
from law_service.domain import (
    ArticleVersion,
    Law,
    LawRelation,
    LawStatus,
    LifecycleEvent,
    LifecycleEventType,
    PendingLifecycleEvent,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork

RECORD_CHANGE = "record_change"
RECORD_CORRECTED = "corrected"
RECORD_WITHDRAWN = "withdrawn"

NO_LIMIT = 1_000_000
_SCALAR_FIELDS = (
    "law_number",
    "title_ar",
    "title_en",
    "year",
    "instrument_type",
    "issuing_authority",
    "status",
    "clearance_level",
    "summary_ar",
    "summary_en",
    "superseded_by_law_id",
)
_LIST_FIELDS = ("domains", "implementing_entities", "keywords", "aliases")


@dataclass(frozen=True)
class Corpus:
    """All laws, links and events of one database."""

    laws: Mapping[str, Law]
    links: Mapping[str, frozenset[LawRelation]]
    """Links that the import made, by the law that makes them."""
    links_by_a_person: tuple[LawRelation, ...]
    events: tuple[LifecycleEvent, ...]

    @property
    def tip_seq(self) -> int:
        return self.events[-1].seq if self.events else 0

    def links_of(self, law_id: str) -> frozenset[LawRelation]:
        return self.links.get(law_id, frozenset())


@dataclass(frozen=True)
class RecordChange:
    """One law that the new import reads differently. `before` or `after` is None if it has no record."""

    law_id: str
    before: Optional[Law]
    after: Optional[Law]
    links_before: frozenset[LawRelation]
    links_after: frozenset[LawRelation]

    @property
    def is_real(self) -> bool:
        if self.links_before != self.links_after:
            return True
        if self.before is None or self.after is None:
            return self.before is not self.after
        return self.before != replace(self.after, version=self.before.version)


def _made_by_the_import(link: LawRelation) -> bool:
    return link.note.startswith(UNCONFIRMED_LINK_MARKER)


def _identity(link: LawRelation) -> tuple[Any, ...]:
    """The database stores one link for each of these. The note and the articles are not part of it."""
    return (link.source_law_id, link.target_law_id, link.relation_type, link.effective_date)


def read_corpus(db_path: Path) -> Corpus:
    with SqliteUnitOfWork(db_path, read_only=True) as uow:
        laws = uow.laws.list_laws(include_drafts=True, limit=NO_LIMIT)
        relations = uow.relations.load_graph().all_relations()
        events = uow.ledger.list_events_since(0, limit=NO_LIMIT)
    links: dict[str, set[LawRelation]] = {}
    for relation in relations:
        if _made_by_the_import(relation):
            links.setdefault(relation.source_law_id, set()).add(relation)
    return Corpus(
        laws={law.id.value: law for law in laws},
        links={source: frozenset(found) for source, found in links.items()},
        links_by_a_person=tuple(r for r in relations if not _made_by_the_import(r)),
        events=tuple(events),
    )


def find_changes(base: Corpus, rebuilt: Corpus) -> list[RecordChange]:
    """Laws that differ. A link that a person already made or confirmed is not a difference."""
    by_a_person = {_identity(link) for link in base.links_by_a_person}
    changes = (
        RecordChange(
            law_id=law_id,
            before=base.laws.get(law_id),
            after=rebuilt.laws.get(law_id),
            links_before=base.links_of(law_id),
            links_after=frozenset(r for r in rebuilt.links_of(law_id) if _identity(r) not in by_a_person),
        )
        for law_id in sorted(base.laws.keys() | rebuilt.laws.keys())
    )
    return [change for change in changes if change.is_real]


# ── Description of a change ──────────────────────────────────────────────────


def _plain(value: Any) -> Any:
    return getattr(value, "value", value)


def _changed_fields(before: Law, after: Law) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for name in _SCALAR_FIELDS:
        old, new = _plain(getattr(before, name)), _plain(getattr(after, name))
        if old != new:
            fields[name] = {"before": old, "after": new}
    for name in ("effective_from", "effective_to"):
        old, new = getattr(before.effective_range, name), getattr(after.effective_range, name)
        if old != new:
            fields[name] = {
                "before": old.isoformat() if old else None,
                "after": new.isoformat() if new else None,
            }
    for name in _LIST_FIELDS:
        old, new = getattr(before, name), getattr(after, name)
        if old != new:
            fields[name] = {
                "added": [item for item in new if item not in old],
                "removed": [item for item in old if item not in new],
            }
    return fields


def _articles(law: Law) -> dict[str, ArticleVersion]:
    """The import stores one version of each article."""
    return {article.article_number: article for article in law.all_article_versions()}


def _changed_articles(before: Law, after: Law) -> dict[str, Any]:
    old, new = _articles(before), _articles(after)

    def content(article: ArticleVersion) -> tuple[Any, ...]:
        return (article.content_hash, article.title_ar, article.title_en, article.amendment_note)

    return {
        "articles_added": [number for number in new if number not in old],
        "article_hashes_added": {
            number: str(article.content_hash)
            for number, article in new.items()
            if number not in old and article.content_hash is not None
        },
        "articles_removed": [number for number in old if number not in new],
        "articles_changed": [
            {
                "article": number,
                "before": str(old[number].content_hash),
                "after": str(article.content_hash),
            }
            for number, article in new.items()
            if number in old and content(old[number]) != content(article)
        ],
    }


def _changed_links(change: RecordChange) -> dict[str, Any]:
    def names(links: Iterable[LawRelation]) -> list[str]:
        return sorted(
            f"{link.relation_type.value}:{link.target_law_id}"
            + (f":{','.join(link.target_articles)}" if link.target_articles else "")
            for link in links
        )

    return {
        "links_added": names(change.links_after - change.links_before),
        "links_removed": names(change.links_before - change.links_after),
    }


def event_for(
    change: RecordChange,
    *,
    first_reason: str,
    replaced_by: Optional[str],
    actor_id: str,
    occurred_at: datetime,
) -> PendingLifecycleEvent:
    law = change.after or change.before
    assert law is not None
    event_type = LifecycleEventType.LAW_CREATED
    to_status = law.status.value
    metadata: dict[str, Any] = {}
    if change.after is None:
        event_type, to_status = LifecycleEventType.LAW_CANCELLED, LawStatus.CANCELLED.value
        reason = "Record withdrawn by the import, not a repeal"
        metadata = {RECORD_CHANGE: RECORD_WITHDRAWN}
        if replaced_by:
            reason += f"; the law is now {replaced_by}"
            metadata["replaced_by"] = replaced_by
    elif change.before is None:
        reason = first_reason
    else:
        reason = "Record corrected by the import, not an amendment"
        details = {
            "fields": _changed_fields(change.before, change.after),
            **_changed_articles(change.before, change.after),
            **_changed_links(change),
        }
        metadata = {RECORD_CHANGE: RECORD_CORRECTED, **{k: v for k, v in details.items() if v}}
    return PendingLifecycleEvent(
        law_id=change.law_id,
        event_type=event_type,
        occurred_at=occurred_at,
        effective_date=law.effective_range.effective_from,
        actor_id=actor_id,
        from_status=change.before.status.value if change.before else None,
        to_status=to_status,
        implementing_entities=law.implementing_entities,
        reason=reason,
        metadata=metadata,
    )
