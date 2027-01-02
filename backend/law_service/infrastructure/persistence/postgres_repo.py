"""PostgreSQL adapters implementing `LawRepositoryPort`, `RelationRepositoryPort`, and `AuditLedgerPort`."""
from __future__ import annotations

import json
from typing import Any, Optional

from law_service.domain import (
    GENESIS_HASH,
    AuditChainTamperError,
    AuditLedgerPort,
    CanonicalLawId,
    ContentHash,
    InstrumentType,
    Law,
    LawRelation,
    LawRepositoryPort,
    LegislationGraph,
    LifecycleEvent,
    RelationRepositoryPort,
    TemporalOverlapError,
    normalize_article_number,
)
from law_service.infrastructure.persistence.mappers import (
    build_aliases_for_law,
    normalize_alias_key,
    row_to_lifecycle_event,
    row_to_relation,
    rows_to_law,
)

# Advisory lock ID that lets one Postgres writer at a time read a law, change it and append to the ledger
LEDGER_ADVISORY_LOCK_KEY = 904218006


def issuer_type_for_instrument(inst: InstrumentType) -> str:
    if inst in (InstrumentType.LEGISLATIVE_DECREE, InstrumentType.PRESIDENTIAL_DECREE):
        return "decree"
    if inst in (InstrumentType.CABINET_RESOLUTION, InstrumentType.NATIONAL_REGULATION):
        return "regulation"
    return "legislative"


def _translate_pg_error(exc: Exception) -> Exception:
    msg = str(exc)
    if "excl_article_version_no_overlap" in msg:
        return TemporalOverlapError(msg)
    if "WORM violation" in msg:
        return AuditChainTamperError(msg)
    return exc


class PostgresAuditLedger(AuditLedgerPort):
    """Append-only WORM hash-chained lifecycle ledger backed by PostgreSQL."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def _dict_cursor(self) -> Any:
        import psycopg2.extras

        return self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    def lock_for_write(self) -> None:
        """Hold the writer lock until the transaction ends."""
        with self._conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (LEDGER_ADVISORY_LOCK_KEY,))

    def get_tip(self) -> tuple[int, str]:
        with self._dict_cursor() as cur:
            cur.execute(
                "SELECT seq, event_hash FROM law_lifecycle_events ORDER BY seq DESC LIMIT 1"
            )
            row = cur.fetchone()
        if row is None:
            return (0, GENESIS_HASH)
        return (int(row["seq"]), str(row["event_hash"]).strip())

    def append_event(self, event: LifecycleEvent) -> None:
        self.lock_for_write()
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
            raise AuditChainTamperError(f"Invalid event_hash on ledger append at seq={event.seq}")

        try:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO law_lifecycle_events (
                        seq, event_id, law_id, event_type, occurred_at, effective_date,
                        actor_id, from_status, to_status, acting_law_id, article_number,
                        article_version, implementing_entities, reason, metadata,
                        prev_hash, event_hash
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                    """,
                    (
                        event.seq,
                        event.event_id,
                        event.law_id,
                        event.event_type.value,
                        event.occurred_at,
                        event.effective_date,
                        event.actor_id,
                        event.from_status,
                        event.to_status,
                        event.acting_law_id,
                        event.article_number,
                        event.article_version,
                        list(event.implementing_entities),
                        event.reason,
                        json.dumps(dict(event.metadata), sort_keys=True, ensure_ascii=False),
                        event.prev_hash,
                        event.event_hash,
                    ),
                )
        except Exception as exc:
            raise _translate_pg_error(exc) from exc

    def get_events_for_law(self, law_id: str) -> list[LifecycleEvent]:
        cid = CanonicalLawId(law_id).value
        with self._dict_cursor() as cur:
            cur.execute(
                "SELECT * FROM law_lifecycle_events WHERE law_id = %s ORDER BY seq ASC",
                (cid,),
            )
            rows = cur.fetchall()
        return [row_to_lifecycle_event(dict(r)) for r in rows]

    def list_events_since(
        self,
        since_seq: int,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[LifecycleEvent]:
        with self._dict_cursor() as cur:
            if entity_id:
                cur.execute(
                    """
                    SELECT * FROM law_lifecycle_events
                    WHERE seq > %s
                      AND %s = ANY(implementing_entities)
                    ORDER BY seq ASC
                    LIMIT %s
                    """,
                    (int(since_seq), entity_id.strip().lower(), int(limit)),
                )
            else:
                cur.execute(
                    """
                    SELECT * FROM law_lifecycle_events
                    WHERE seq > %s
                    ORDER BY seq ASC
                    LIMIT %s
                    """,
                    (int(since_seq), int(limit)),
                )
            rows = cur.fetchall()
        return [row_to_lifecycle_event(dict(r)) for r in rows]


class PostgresLawRepository(LawRepositoryPort):
    """PostgreSQL repository for `Law` aggregates, `ArticleVersion`s, suspensions, and aliases."""

    def __init__(
        self,
        conn: Any,
        ledger: Optional[AuditLedgerPort] = None,
    ) -> None:
        self._conn = conn
        self._ledger = ledger

    def _dict_cursor(self) -> Any:
        import psycopg2.extras

        return self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    def get_by_id(self, law_id: str) -> Optional[Law]:
        try:
            cid = CanonicalLawId(law_id).value
        except Exception:
            return None

        with self._dict_cursor() as cur:
            cur.execute("SELECT * FROM laws WHERE id = %s OR canonical_id = %s LIMIT 1", (cid, cid))
            law_row = cur.fetchone()
            if law_row is None:
                return None
            actual_id = str(law_row["id"])

            cur.execute(
                """
                SELECT * FROM law_article_versions
                WHERE law_id = %s
                ORDER BY article_number ASC, version ASC
                """,
                (actual_id,),
            )
            art_rows = cur.fetchall()

            cur.execute(
                "SELECT * FROM law_suspensions WHERE law_id = %s ORDER BY id ASC",
                (actual_id,),
            )
            susp_rows = cur.fetchall()

            aliases = law_row.get("aliases")
            if aliases is None:  # saved before migration 007
                cur.execute(
                    "SELECT raw_alias FROM law_aliases WHERE law_id = %s",
                    (actual_id,),
                )
                aliases = [str(r["raw_alias"]) for r in cur.fetchall()]

        return rows_to_law(
            dict(law_row),
            [dict(r) for r in art_rows],
            [dict(r) for r in susp_rows],
            explicit_aliases=aliases,
        )

    def resolve_alias(self, alias_or_number: str) -> Optional[str]:
        norm = normalize_alias_key(alias_or_number)
        if not norm:
            return None
        with self._dict_cursor() as cur:
            cur.execute(
                "SELECT law_id FROM law_aliases WHERE normalized_alias = %s",
                (norm,),
            )
            row = cur.fetchone()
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
        clauses = ["TRUE"]
        params: list[Any] = []
        if not include_drafts:
            clauses.append("status::text <> 'draft'")
        if domain:
            clauses.append("(%s = ANY(scope) OR domain = %s)")
            d = domain.strip().lower()
            params.extend([d, d])
        if entity_id:
            clauses.append("%s = ANY(implementing_entities)")
            params.append(entity_id.strip().lower())

        sql = f"""
            SELECT id FROM laws
            WHERE {" AND ".join(clauses)}
            ORDER BY authority_rank DESC, year DESC, id ASC
            LIMIT %s OFFSET %s
        """
        params.extend([int(limit), int(offset)])
        with self._dict_cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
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
        with self._dict_cursor() as cur:
            if law_id is not None:
                cid = CanonicalLawId(law_id).value
                cur.execute(
                    """
                    SELECT law_id, article_number, version, text_ar, text_en, content_hash
                    FROM law_article_versions
                    WHERE law_id = %s
                    ORDER BY law_id ASC, article_number ASC, version ASC
                    """,
                    (cid,),
                )
            else:
                cur.execute(
                    """
                    SELECT law_id, article_number, version, text_ar, text_en, content_hash
                    FROM law_article_versions
                    ORDER BY law_id ASC, article_number ASC, version ASC
                    """
                )
            rows = cur.fetchall()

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
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO laws (
                        id, canonical_id, law_number, title_ar, title_en, year,
                        status, issuer_type, scope, domain, instrument_type,
                        authority_rank, issuing_authority, entry_into_force_date,
                        end_of_application_date, implementing_entities, clearance_level,
                        summary_ar, summary_en, keywords, superseded_by_law_id, aggregate_version,
                        aliases
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s::law_status_enum, %s::issuer_type_enum, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s, %s,
                        %s, %s, %s::jsonb, %s, %s,
                        %s::jsonb
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        canonical_id            = EXCLUDED.canonical_id,
                        law_number              = EXCLUDED.law_number,
                        title_ar                = EXCLUDED.title_ar,
                        title_en                = EXCLUDED.title_en,
                        year                    = EXCLUDED.year,
                        status                  = EXCLUDED.status,
                        issuer_type             = EXCLUDED.issuer_type,
                        scope                   = EXCLUDED.scope,
                        domain                  = EXCLUDED.domain,
                        instrument_type         = EXCLUDED.instrument_type,
                        authority_rank          = EXCLUDED.authority_rank,
                        issuing_authority       = EXCLUDED.issuing_authority,
                        entry_into_force_date   = EXCLUDED.entry_into_force_date,
                        end_of_application_date = EXCLUDED.end_of_application_date,
                        implementing_entities   = EXCLUDED.implementing_entities,
                        clearance_level         = EXCLUDED.clearance_level,
                        summary_ar              = EXCLUDED.summary_ar,
                        summary_en              = EXCLUDED.summary_en,
                        keywords                = EXCLUDED.keywords,
                        superseded_by_law_id    = EXCLUDED.superseded_by_law_id,
                        aggregate_version       = EXCLUDED.aggregate_version,
                        aliases                 = EXCLUDED.aliases,
                        updated_at              = now()
                    """,
                    (
                        cid,
                        cid,
                        law.law_number,
                        law.title_ar,
                        law.title_en,
                        law.year,
                        law.status.value,
                        issuer_type_for_instrument(law.instrument_type),
                        list(law.domains),
                        law.domains[0] if law.domains else "general",
                        law.instrument_type.value,
                        int(law.authority_rank or law.instrument_type.authority_rank),
                        law.issuing_authority,
                        law.effective_range.effective_from,
                        law.effective_range.effective_to,
                        list(law.implementing_entities),
                        int(law.clearance_level),
                        law.summary_ar,
                        law.summary_en,
                        json.dumps(list(law.keywords), ensure_ascii=False),
                        law.superseded_by_law_id,
                        law.version,
                        json.dumps(list(law.aliases), ensure_ascii=False),
                    ),
                )

                cur.execute("DELETE FROM law_suspensions WHERE law_id = %s", (cid,))
                for win in law.suspensions:
                    cur.execute(
                        """
                        INSERT INTO law_suspensions (law_id, effective_from, effective_to, acting_law_id, reason)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            cid,
                            win.effective_range.effective_from,
                            win.effective_range.effective_to,
                            win.acting_law_id,
                            win.reason,
                        ),
                    )

                all_versions = sorted(
                    law.all_article_versions(),
                    key=lambda v: (v.article_number, v.version),
                )
                cur.execute(
                    "SELECT article_number, version FROM law_article_versions WHERE law_id = %s",
                    (cid,),
                )
                existing_keys = {(str(r[0]), int(r[1])) for r in cur.fetchall()}

                to_update = [v for v in all_versions if (v.article_number, v.version) in existing_keys]
                to_insert = [v for v in all_versions if (v.article_number, v.version) not in existing_keys]

                for art in to_update:
                    cur.execute(
                        """
                        UPDATE law_article_versions
                        SET title_ar             = %s,
                            title_en             = %s,
                            text_ar              = %s,
                            text_en              = %s,
                            status               = %s,
                            effective_from       = %s,
                            effective_to         = %s,
                            enacted_by_law_id    = %s,
                            superseded_by_law_id = %s,
                            amendment_note       = %s,
                            content_hash         = %s
                        WHERE law_id = %s AND article_number = %s AND version = %s
                        """,
                        (
                            art.title_ar,
                            art.title_en,
                            art.text_ar,
                            art.text_en,
                            art.status.value,
                            art.effective_range.effective_from,
                            art.effective_range.effective_to,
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
                    cur.execute(
                        """
                        INSERT INTO law_articles (law_id, article_number)
                        VALUES (%s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (cid, art.article_number),
                    )
                    cur.execute(
                        """
                        INSERT INTO law_article_versions (
                            law_id, article_number, version, title_ar, title_en,
                            text_ar, text_en, status, effective_from, effective_to,
                            enacted_by_law_id, superseded_by_law_id, amendment_note, content_hash
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                            art.effective_range.effective_from,
                            art.effective_range.effective_to,
                            art.enacted_by_law_id,
                            art.superseded_by_law_id,
                            art.amendment_note,
                            str(art.content_hash),
                        ),
                    )

                cur.execute("DELETE FROM law_aliases WHERE law_id = %s", (cid,))
                for norm_alias, raw_alias in build_aliases_for_law(law).items():
                    cur.execute(
                        """
                        INSERT INTO law_aliases (normalized_alias, law_id, raw_alias)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (normalized_alias) DO UPDATE SET
                            law_id = EXCLUDED.law_id,
                            raw_alias = EXCLUDED.raw_alias
                        """,
                        (norm_alias, cid, raw_alias),
                    )

            if self._ledger is not None:
                for p_ev in law.pull_pending_events():
                    tip_seq, tip_hash = self._ledger.get_tip()
                    sequenced = p_ev.to_sequenced(seq=tip_seq + 1, prev_hash=tip_hash)
                    self._ledger.append_event(sequenced)

        except Exception as exc:
            raise _translate_pg_error(exc) from exc


class PostgresRelationRepository(RelationRepositoryPort):
    """PostgreSQL repository for legislative DAG relations with cycle validation on insert."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def _dict_cursor(self) -> Any:
        import psycopg2.extras

        return self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    def add_relation(self, relation: LawRelation) -> None:
        graph = self.load_graph()
        graph.add_relation(relation)
        try:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO law_relations (
                        source_law_id, target_law_id, relation_type,
                        effective_date, target_articles, note
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        relation.source_law_id,
                        relation.target_law_id,
                        relation.relation_type.value,
                        relation.effective_date,
                        list(relation.target_articles),
                        relation.note,
                    ),
                )
        except Exception as exc:
            raise _translate_pg_error(exc) from exc

    def get_relations_for_law(self, law_id: str) -> list[LawRelation]:
        cid = CanonicalLawId(law_id).value
        with self._dict_cursor() as cur:
            cur.execute(
                """
                SELECT * FROM law_relations
                WHERE source_law_id = %s OR target_law_id = %s
                ORDER BY effective_date ASC, source_law_id ASC
                """,
                (cid, cid),
            )
            rows = cur.fetchall()
        return [row_to_relation(dict(r)) for r in rows]

    def load_graph(self) -> LegislationGraph:
        with self._dict_cursor() as cur:
            cur.execute("SELECT * FROM law_relations ORDER BY effective_date ASC")
            rows = cur.fetchall()
        return LegislationGraph(row_to_relation(dict(r)) for r in rows)
