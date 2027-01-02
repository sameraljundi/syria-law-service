"""SQLite adapters implementing `LawRepositoryPort`, `RelationRepositoryPort`, and `AuditLedgerPort`."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

from law_service.domain import (
    GENESIS_HASH,
    AuditChainTamperError,
    AuditLedgerPort,
    CanonicalLawId,
    ContentHash,
    Law,
    LawRelation,
    LawRepositoryPort,
    LegislationGraph,
    LifecycleEvent,
    RelationRepositoryPort,
    TemporalOverlapError,
    UnauthorizedActionError,
    normalize_article_number,
)
from law_service.infrastructure.persistence.mappers import (
    build_aliases_for_law,
    normalize_alias_key,
    row_to_lifecycle_event,
    row_to_relation,
    rows_to_law,
)

_SCHEMA_SQL_PATH = Path(__file__).resolve().parent / "schema_sqlite.sql"


def apply_sqlite_schema(conn: sqlite3.Connection) -> None:
    """Apply `schema_sqlite.sql` idempotently onto an open SQLite connection."""
    sql = _SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    conn.executescript(sql)


def _translate_sqlite_error(exc: sqlite3.Error) -> Exception:
    msg = str(exc)
    if "Temporal overlap" in msg:
        return TemporalOverlapError(msg)
    if "WORM violation" in msg:
        return AuditChainTamperError(msg)
    if "readonly database" in msg.lower():
        return UnauthorizedActionError("Offline snapshot SQLite database is strictly read-only")
    return exc


class SqliteAuditLedger(AuditLedgerPort):
    """Append-only WORM hash-chained lifecycle ledger backed by SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_tip(self) -> tuple[int, str]:
        row = self._conn.execute(
            "SELECT seq, event_hash FROM law_lifecycle_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return (0, GENESIS_HASH)
        return (int(row["seq"]), str(row["event_hash"]))

    def append_event(self, event: LifecycleEvent) -> None:
        tip_seq, tip_hash = self.get_tip()
        if event.seq != tip_seq + 1:
            raise AuditChainTamperError(
                f"Non-monotonic ledger append: tip_seq={tip_seq}, attempted seq={event.seq}"
            )
        if event.prev_hash != tip_hash:
            raise AuditChainTamperError(
                f"Broken prev_hash on ledger append at seq={event.seq}: expected {tip_hash}, got {event.prev_hash}"
            )
        expected_hash = event.compute_expected_hash()
        if event.event_hash != expected_hash:
            raise AuditChainTamperError(
                f"Invalid event_hash on ledger append at seq={event.seq}"
            )
        try:
            self._conn.execute(
                """
                INSERT INTO law_lifecycle_events (
                    seq, event_id, law_id, event_type, occurred_at, effective_date,
                    actor_id, from_status, to_status, acting_law_id, article_number,
                    article_version, implementing_entities, reason, metadata_json,
                    prev_hash, event_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.seq,
                    event.event_id,
                    event.law_id,
                    event.event_type.value,
                    event.occurred_at.isoformat(),
                    event.effective_date.isoformat(),
                    event.actor_id,
                    event.from_status,
                    event.to_status,
                    event.acting_law_id,
                    event.article_number,
                    event.article_version,
                    json.dumps(list(event.implementing_entities), ensure_ascii=False),
                    event.reason,
                    json.dumps(dict(event.metadata), sort_keys=True, ensure_ascii=False),
                    event.prev_hash,
                    event.event_hash,
                ),
            )
        except sqlite3.Error as exc:
            raise _translate_sqlite_error(exc) from exc

    def get_events_for_law(self, law_id: str) -> list[LifecycleEvent]:
        cid = CanonicalLawId(law_id).value
        rows = self._conn.execute(
            "SELECT * FROM law_lifecycle_events WHERE law_id = ? ORDER BY seq ASC",
            (cid,),
        ).fetchall()
        return [row_to_lifecycle_event(dict(r)) for r in rows]

    def list_events_since(
        self,
        since_seq: int,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[LifecycleEvent]:
        if entity_id:
            norm_ent = entity_id.strip().lower()
            rows = self._conn.execute(
                """
                SELECT e.*
                FROM law_lifecycle_events e
                WHERE e.seq > ?
                  AND EXISTS (
                      SELECT 1 FROM json_each(e.implementing_entities) je
                      WHERE je.value = ?
                  )
                ORDER BY e.seq ASC
                LIMIT ?
                """,
                (int(since_seq), norm_ent, int(limit)),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM law_lifecycle_events
                WHERE seq > ?
                ORDER BY seq ASC
                LIMIT ?
                """,
                (int(since_seq), int(limit)),
            ).fetchall()
        return [row_to_lifecycle_event(dict(r)) for r in rows]


class SqliteLawRepository(LawRepositoryPort):
    """SQLite repository for `Law` aggregates, `ArticleVersion`s, suspensions, and aliases."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        ledger: Optional[AuditLedgerPort] = None,
    ) -> None:
        self._conn = conn
        self._ledger = ledger

    def get_by_id(self, law_id: str) -> Optional[Law]:
        try:
            cid = CanonicalLawId(law_id).value
        except Exception:
            return None
        law_row = self._conn.execute(
            "SELECT * FROM laws WHERE id = ?",
            (cid,),
        ).fetchone()
        if law_row is None:
            return None

        art_rows = self._conn.execute(
            """
            SELECT * FROM law_article_versions
            WHERE law_id = ?
            ORDER BY article_number ASC, version ASC
            """,
            (cid,),
        ).fetchall()
        susp_rows = self._conn.execute(
            "SELECT * FROM law_suspensions WHERE law_id = ? ORDER BY id ASC",
            (cid,),
        ).fetchall()

        return rows_to_law(
            dict(law_row),
            [dict(r) for r in art_rows],
            [dict(r) for r in susp_rows],
        )

    def resolve_alias(self, alias_or_number: str) -> Optional[str]:
        norm = normalize_alias_key(alias_or_number)
        if not norm:
            return None
        row = self._conn.execute(
            "SELECT law_id FROM law_aliases WHERE normalized_alias = ?",
            (norm,),
        ).fetchone()
        return str(row["law_id"]) if row is not None else None

    def list_laws(
        self,
        *,
        domain: Optional[str] = None,
        entity_id: Optional[str] = None,
        include_drafts: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Law]:
        clauses: list[str] = ["1 = 1"]
        params: list[object] = []

        if not include_drafts:
            clauses.append("status <> 'draft'")
        if domain:
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(domains_json) jd WHERE jd.value = ?)"
            )
            params.append(domain.strip().lower())
        if entity_id:
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(implementing_entities) je WHERE je.value = ?)"
            )
            params.append(entity_id.strip().lower())

        sql = f"""
            SELECT id FROM laws
            WHERE {" AND ".join(clauses)}
            ORDER BY authority_rank DESC, year DESC, id ASC
            LIMIT ? OFFSET ?
        """
        params.extend([int(limit), int(offset)])
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        out: list[Law] = []
        for r in rows:
            loaded = self.get_by_id(str(r["id"]))
            if loaded is not None:
                out.append(loaded)
        return out

    def read_verified_article_hashes(
        self,
        law_id: Optional[str] = None,
    ) -> dict[str, dict[tuple[str, int], str]]:
        if law_id is not None:
            cid = CanonicalLawId(law_id).value
            rows = self._conn.execute(
                """
                SELECT law_id, article_number, version, text_ar, text_en, content_hash
                FROM law_article_versions
                WHERE law_id = ?
                ORDER BY law_id ASC, article_number ASC, version ASC
                """,
                (cid,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT law_id, article_number, version, text_ar, text_en, content_hash
                FROM law_article_versions
                ORDER BY law_id ASC, article_number ASC, version ASC
                """
            ).fetchall()

        out: dict[str, dict[tuple[str, int], str]] = {}
        for row in rows:
            lid = CanonicalLawId(str(row["law_id"])).value
            art_num = normalize_article_number(str(row["article_number"]))
            ver = int(row["version"])
            actual = str(
                ContentHash.for_article(
                    law_id=lid,
                    article_number=art_num,
                    version=ver,
                    text_ar=str(row["text_ar"]),
                    text_en=row["text_en"],
                )
            )
            stored = str(row["content_hash"] or "").strip().lower()
            if stored and stored != actual:
                raise AuditChainTamperError(
                    f"Article content_hash mismatch on {lid} Art.{art_num} v{ver}: "
                    f"stored {stored}, computed {actual}"
                )
            out.setdefault(lid, {})[(art_num, ver)] = actual
        return out

    def save(self, law: Law) -> None:
        cid = law.id.value
        try:
            self._conn.execute(
                """
                INSERT INTO laws (
                    id, canonical_id, law_number, title_ar, title_en, year,
                    instrument_type, authority_rank, issuing_authority, status,
                    entry_into_force_date, end_of_application_date, domains_json,
                    implementing_entities, clearance_level, summary_ar, summary_en,
                    keywords_json, aliases_json, superseded_by_law_id, aggregate_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    law_number              = excluded.law_number,
                    title_ar                = excluded.title_ar,
                    title_en                = excluded.title_en,
                    year                    = excluded.year,
                    instrument_type         = excluded.instrument_type,
                    authority_rank          = excluded.authority_rank,
                    issuing_authority       = excluded.issuing_authority,
                    status                  = excluded.status,
                    entry_into_force_date   = excluded.entry_into_force_date,
                    end_of_application_date = excluded.end_of_application_date,
                    domains_json            = excluded.domains_json,
                    implementing_entities   = excluded.implementing_entities,
                    clearance_level         = excluded.clearance_level,
                    summary_ar              = excluded.summary_ar,
                    summary_en              = excluded.summary_en,
                    keywords_json           = excluded.keywords_json,
                    aliases_json            = excluded.aliases_json,
                    superseded_by_law_id    = excluded.superseded_by_law_id,
                    aggregate_version       = excluded.aggregate_version,
                    updated_at              = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
                """,
                (
                    cid,
                    cid,
                    law.law_number,
                    law.title_ar,
                    law.title_en,
                    law.year,
                    law.instrument_type.value,
                    int(law.authority_rank or law.instrument_type.authority_rank),
                    law.issuing_authority,
                    law.status.value,
                    law.effective_range.effective_from.isoformat(),
                    law.effective_range.effective_to.isoformat()
                    if law.effective_range.effective_to
                    else None,
                    json.dumps(list(law.domains), ensure_ascii=False),
                    json.dumps(list(law.implementing_entities), ensure_ascii=False),
                    int(law.clearance_level),
                    law.summary_ar,
                    law.summary_en,
                    json.dumps(list(law.keywords), ensure_ascii=False),
                    json.dumps(list(law.aliases), ensure_ascii=False),
                    law.superseded_by_law_id,
                    law.version,
                ),
            )

            # Replace suspension windows atomically
            self._conn.execute("DELETE FROM law_suspensions WHERE law_id = ?", (cid,))
            for win in law.suspensions:
                self._conn.execute(
                    """
                    INSERT INTO law_suspensions (law_id, effective_from, effective_to, acting_law_id, reason)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        win.effective_range.effective_from.isoformat(),
                        win.effective_range.effective_to.isoformat()
                        if win.effective_range.effective_to
                        else None,
                        win.acting_law_id,
                        win.reason,
                    ),
                )

            # Persist articles & versions in ascending version order so closed older versions
            # update their `effective_to` BEFORE newly added active versions are inserted.
            all_versions = sorted(
                law.all_article_versions(),
                key=lambda v: (v.article_number, v.version),
            )
            existing_keys = {
                (str(r["article_number"]), int(r["version"]))
                for r in self._conn.execute(
                    "SELECT article_number, version FROM law_article_versions WHERE law_id = ?",
                    (cid,),
                ).fetchall()
            }

            to_update = [v for v in all_versions if (v.article_number, v.version) in existing_keys]
            to_insert = [v for v in all_versions if (v.article_number, v.version) not in existing_keys]

            for art in to_update:
                self._conn.execute(
                    """
                    UPDATE law_article_versions
                    SET title_ar             = ?,
                        title_en             = ?,
                        text_ar              = ?,
                        text_en              = ?,
                        status               = ?,
                        effective_from       = ?,
                        effective_to         = ?,
                        enacted_by_law_id    = ?,
                        superseded_by_law_id = ?,
                        amendment_note       = ?,
                        content_hash         = ?
                    WHERE law_id = ? AND article_number = ? AND version = ?
                    """,
                    (
                        art.title_ar,
                        art.title_en,
                        art.text_ar,
                        art.text_en,
                        art.status.value,
                        art.effective_range.effective_from.isoformat(),
                        art.effective_range.effective_to.isoformat()
                        if art.effective_range.effective_to
                        else None,
                        art.enacted_by_law_id,
                        art.superseded_by_law_id,
                        art.amendment_note,
                        str(art.content_hash),
                        cid,
                        art.article_number,
                        art.version,
                    ),
                )

            for art in to_insert:
                self._conn.execute(
                    "INSERT OR IGNORE INTO law_articles (law_id, article_number) VALUES (?, ?)",
                    (cid, art.article_number),
                )
                self._conn.execute(
                    """
                    INSERT INTO law_article_versions (
                        law_id, article_number, version, title_ar, title_en,
                        text_ar, text_en, status, effective_from, effective_to,
                        enacted_by_law_id, superseded_by_law_id, amendment_note, content_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        art.article_number,
                        art.version,
                        art.title_ar,
                        art.title_en,
                        art.text_ar,
                        art.text_en,
                        art.status.value,
                        art.effective_range.effective_from.isoformat(),
                        art.effective_range.effective_to.isoformat()
                        if art.effective_range.effective_to
                        else None,
                        art.enacted_by_law_id,
                        art.superseded_by_law_id,
                        art.amendment_note,
                        str(art.content_hash),
                    ),
                )

            # Refresh normalized aliases
            self._conn.execute("DELETE FROM law_aliases WHERE law_id = ?", (cid,))
            for norm_alias, raw_alias in build_aliases_for_law(law).items():
                self._conn.execute(
                    """
                    INSERT INTO law_aliases (normalized_alias, law_id, raw_alias)
                    VALUES (?, ?, ?)
                    ON CONFLICT(normalized_alias) DO UPDATE SET
                        law_id = excluded.law_id,
                        raw_alias = excluded.raw_alias
                    """,
                    (norm_alias, cid, raw_alias),
                )

            # Sequence & append any uncommitted domain events into the WORM ledger
            if self._ledger is not None:
                pending = law.pull_pending_events()
                for p_ev in pending:
                    tip_seq, tip_hash = self._ledger.get_tip()
                    sequenced = p_ev.to_sequenced(seq=tip_seq + 1, prev_hash=tip_hash)
                    self._ledger.append_event(sequenced)

        except sqlite3.Error as exc:
            raise _translate_sqlite_error(exc) from exc


class SqliteRelationRepository(RelationRepositoryPort):
    """SQLite repository for legislative DAG relations with cycle validation on insert."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add_relation(self, relation: LawRelation) -> None:
        graph = self.load_graph()
        graph.add_relation(relation)  # enforces DAG acyclicity before SQL write
        try:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO law_relations (
                    source_law_id, target_law_id, relation_type,
                    effective_date, target_articles, note
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    relation.source_law_id,
                    relation.target_law_id,
                    relation.relation_type.value,
                    relation.effective_date.isoformat(),
                    json.dumps(list(relation.target_articles), ensure_ascii=False),
                    relation.note,
                ),
            )
        except sqlite3.Error as exc:
            raise _translate_sqlite_error(exc) from exc

    def get_relations_for_law(self, law_id: str) -> list[LawRelation]:
        cid = CanonicalLawId(law_id).value
        rows = self._conn.execute(
            """
            SELECT * FROM law_relations
            WHERE source_law_id = ? OR target_law_id = ?
            ORDER BY effective_date ASC, source_law_id ASC
            """,
            (cid, cid),
        ).fetchall()
        return [row_to_relation(dict(r)) for r in rows]

    def load_graph(self) -> LegislationGraph:
        rows = self._conn.execute(
            "SELECT * FROM law_relations ORDER BY effective_date ASC"
        ).fetchall()
        return LegislationGraph(row_to_relation(dict(r)) for r in rows)
