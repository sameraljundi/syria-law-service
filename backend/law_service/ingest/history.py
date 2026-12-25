"""Continue the event log of the accepted database when a new import replaces it.

An import reads every source again into an empty database, so its own event log starts at 1. An
installation that loaded an earlier release refuses a release whose log is shorter, and a new log can
be shorter, for example after two duplicate laws are merged. This module therefore copies the accepted
database, changes only what the new import read differently, and adds one event for each law it changed.

What a person entered or changed always stays. The import reports it when it reads such a law differently.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Iterable

from law_service.domain import (
    GraphCycleError,
    LawRelation,
    LegislationGraph,
    verify_event_chain,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork, init_sqlite_database
from law_service.infrastructure.persistence.mappers import build_aliases_for_law
from law_service.ingest.marsoum_archive import ID_CORRECTED_PREFIX
from law_service.ingest.record_changes import (
    NO_LIMIT,
    Corpus,
    RecordChange,
    event_for,
    find_changes,
    read_corpus,
)


class HistoryError(RuntimeError):
    """Raised when the new database does not continue the accepted one exactly."""


@dataclass(frozen=True)
class HistoryUpdate:
    """What a new import added to the event log of the accepted database."""

    base_tip_seq: int
    tip_seq: int
    added: tuple[str, ...] = ()
    corrected: tuple[str, ...] = ()
    withdrawn: tuple[str, ...] = ()
    held_back: tuple[str, ...] = ()
    """Laws the import reads differently, but that rest on a person's change. They were left as they are."""
    links_left_out: tuple[str, ...] = ()
    """Links that would make a circle with links that were kept."""
    names_changed: bool = False
    """The lookup table of names was rebuilt. It is derived from the laws, so this adds no event."""

    @property
    def has_changes(self) -> bool:
        return self.names_changed or self.tip_seq > self.base_tip_seq


@dataclass(frozen=True)
class _Plan:
    changes: tuple[RecordChange, ...]
    held_back: frozenset[str]
    links_left_out: tuple[LawRelation, ...]


def _order(link: LawRelation) -> tuple[str, str, str]:
    return (link.relation_type.value, link.target_law_id, link.effective_date.isoformat())


# ── What may change ──────────────────────────────────────────────────────────


def _laws_changed_by_a_person(corpus: Corpus, actor_id: str) -> frozenset[str]:
    return frozenset(event.law_id for event in corpus.events if event.actor_id != actor_id)


def _held_back(
    changes: Iterable[RecordChange], base: Corpus, by_a_person: frozenset[str], actor_id: str
) -> frozenset[str]:
    """Laws a person changed, and laws the import no longer has although a kept link names them."""
    imported = {event.law_id for event in base.events if event.actor_id == actor_id}
    held = {c.law_id for c in changes if c.law_id in by_a_person and (c.after or c.law_id in imported)}
    withdrawn = {c.law_id for c in changes if c.after is None and c.law_id not in by_a_person}
    kept_links = [
        *base.links_by_a_person,
        *(link for law_id in by_a_person for link in base.links_of(law_id)),
    ]
    while kept_links:
        named = {law_id for link in kept_links for law_id in (link.source_law_id, link.target_law_id)}
        newly_held = (withdrawn & named) - held
        held |= newly_held
        kept_links = [link for law_id in newly_held for link in base.links_of(law_id)]
    return frozenset(held)


def _leave_out_circles(
    changes: Iterable[RecordChange], base: Corpus
) -> tuple[tuple[RecordChange, ...], tuple[LawRelation, ...]]:
    """Drop links that would make a circle with the links that stay, as the first import does."""
    ordered = tuple(changes)
    changing = {change.law_id for change in ordered}
    graph = LegislationGraph(base.links_by_a_person)
    for law_id, links in base.links.items():
        if law_id not in changing:
            for link in links:
                graph.add_relation(link)
    possible: list[RecordChange] = []
    left_out: list[LawRelation] = []
    for change in ordered:
        accepted: set[LawRelation] = set()
        for link in sorted(change.links_after, key=_order):
            try:
                graph.add_relation(link)
                accepted.add(link)
            except GraphCycleError:
                left_out.append(link)
        possible.append(replace(change, links_after=frozenset(accepted)))
    return tuple(change for change in possible if change.is_real), tuple(left_out)


def _plan(base: Corpus, rebuilt: Corpus, actor_id: str) -> _Plan:
    found = find_changes(base, rebuilt)
    by_a_person = _laws_changed_by_a_person(base, actor_id)
    held = _held_back(found, base, by_a_person, actor_id)
    changes, left_out = _leave_out_circles(
        (c for c in found if c.law_id not in held and c.law_id not in by_a_person), base
    )
    return _Plan(changes=changes, held_back=held, links_left_out=left_out)


# ── Writing ──────────────────────────────────────────────────────────────────


def _copy_database(source: Path, target: Path) -> None:
    target.unlink(missing_ok=True)
    old = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
    new = sqlite3.connect(target)
    try:
        old.backup(new)
    finally:
        new.close()
        old.close()
    init_sqlite_database(target).close()


def _write_laws_and_links(uow: SqliteUnitOfWork, changes: Iterable[RecordChange]) -> None:
    ordered = tuple(changes)
    for change in ordered:
        # Deleting the row also deletes its articles, search entries, suspensions and names
        uow.connection.execute("DELETE FROM laws WHERE id = ?", (change.law_id,))
        uow.connection.executemany(
            "DELETE FROM law_relations WHERE source_law_id = ? AND target_law_id = ?"
            " AND relation_type = ? AND effective_date = ? AND note = ?",
            [
                (r.source_law_id, r.target_law_id, r.relation_type.value, r.effective_date.isoformat(), r.note)
                for r in change.links_before
            ],
        )
        if change.after is not None:
            # A higher version would make citations of the law look amended
            version = change.before.version if change.before else change.after.version
            uow.laws.save(replace(change.after, version=version))
    for change in ordered:
        for link in sorted(change.links_after, key=_order):
            uow.relations.add_relation(link)


def _read_names(uow: SqliteUnitOfWork) -> frozenset[tuple[str, ...]]:
    rows = uow.connection.execute("SELECT normalized_alias, law_id, raw_alias FROM law_aliases")
    return frozenset(tuple(row) for row in rows)


def _write_names(uow: SqliteUnitOfWork, base: Corpus, rebuilt: Corpus, kept: frozenset[str]) -> None:
    """Rebuild the names. The last law wins a shared one: the import's order first, then kept laws.

    Saving only the changed laws would lose a name that a wrong law held and an unchanged law should get.
    """
    read_at = {event.law_id: event.seq for event in rebuilt.events}
    changed_at = {event.law_id: event.seq for event in base.events}

    def order(law_id: str) -> tuple[bool, int]:
        is_kept = law_id in kept or law_id not in read_at
        return (is_kept, changed_at.get(law_id, 0) if is_kept else read_at[law_id])

    laws = uow.laws.list_laws(include_drafts=True, limit=NO_LIMIT)
    names = {
        name: (name, law.id.value, raw)
        for law in sorted(laws, key=lambda law: order(law.id.value))
        for name, raw in build_aliases_for_law(law).items()
    }
    uow.connection.execute("DELETE FROM law_aliases")
    uow.connection.executemany(
        "INSERT INTO law_aliases (normalized_alias, law_id, raw_alias) VALUES (?, ?, ?)", names.values()
    )


def _append_events(
    uow: SqliteUnitOfWork,
    changes: Iterable[RecordChange],
    rebuilt: Corpus,
    *,
    actor_id: str,
    occurred_at: datetime,
) -> None:
    first_reasons = {event.law_id: event.reason for event in rebuilt.events}
    replacements = {
        word[len(ID_CORRECTED_PREFIX) :]: law_id
        for law_id, law in rebuilt.laws.items()
        for word in law.keywords
        if word.startswith(ID_CORRECTED_PREFIX)
    }
    for change in changes:
        pending = event_for(
            change,
            first_reason=first_reasons.get(change.law_id, ""),
            replaced_by=replacements.get(change.law_id),
            actor_id=actor_id,
            occurred_at=occurred_at,
        )
        seq, tip_hash = uow.ledger.get_tip()
        uow.ledger.append_event(pending.to_sequenced(seq=seq + 1, prev_hash=tip_hash))


def _check_result(target: Corpus, base: Corpus, rebuilt: Corpus, actor_id: str) -> None:
    verify_event_chain(target.events)
    if target.events[: len(base.events)] != base.events:
        raise HistoryError("The new event log does not start with the events of the accepted database")
    left = _plan(target, rebuilt, actor_id).changes
    if left:
        names = ", ".join(change.law_id for change in left[:5])
        raise HistoryError(f"{len(left)} laws differ from what the import read: {names}")


def continue_history(
    *, base_db: Path, rebuilt_db: Path, target_db: Path, actor_id: str, occurred_at: datetime
) -> HistoryUpdate:
    """Write `target_db`: the accepted `base_db` and its whole event log, updated to what `rebuilt_db` holds.

    `base_db` and `rebuilt_db` are only read. `actor_id` tells the events of the import from those
    of a person.
    """
    _copy_database(base_db, target_db)
    try:
        # Read the copy, so that a change made to the accepted database meanwhile is not half included
        base = read_corpus(target_db)
        verify_event_chain(base.events)
        rebuilt = read_corpus(rebuilt_db)
        plan = _plan(base, rebuilt, actor_id)
        kept = plan.held_back | _laws_changed_by_a_person(base, actor_id)
        with SqliteUnitOfWork(target_db) as uow:
            names_before = _read_names(uow)
            _write_laws_and_links(uow, plan.changes)
            _write_names(uow, base, rebuilt, kept)
            names_changed = _read_names(uow) != names_before
            _append_events(uow, plan.changes, rebuilt, actor_id=actor_id, occurred_at=occurred_at)
            uow.commit()
        target = read_corpus(target_db)
        _check_result(target, base, rebuilt, actor_id)
    except BaseException:
        target_db.unlink(missing_ok=True)
        raise
    return HistoryUpdate(
        base_tip_seq=base.tip_seq,
        tip_seq=target.tip_seq,
        added=tuple(c.law_id for c in plan.changes if c.before is None),
        corrected=tuple(c.law_id for c in plan.changes if c.before and c.after),
        withdrawn=tuple(c.law_id for c in plan.changes if c.after is None),
        held_back=tuple(sorted(plan.held_back)),
        links_left_out=tuple(
            f"{r.source_law_id} {r.relation_type.value} {r.target_law_id}" for r in plan.links_left_out
        ),
        names_changed=names_changed,
    )
