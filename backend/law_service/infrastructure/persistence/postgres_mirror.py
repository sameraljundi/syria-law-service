"""PostgreSQL as the durable authority store, with a local SQLite mirror that serves every read.

Writes commit to PostgreSQL first. The mirror then copies the laws whose ledger events it has not
seen, so a restart loses nothing and reads neither wait on nor consume the remote database.
"""
from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from law_service.domain import AuditChainTamperError, UnitOfWorkPort
from law_service.infrastructure.persistence.mappers import map_instrument_type
from law_service.infrastructure.persistence.postgres_repo import (
    LEDGER_ADVISORY_LOCK_KEY,
    issuer_type_for_instrument,
)
from law_service.infrastructure.persistence.uow import SqliteUnitOfWork, init_sqlite_database

_log = logging.getLogger(__name__)

_LAW_COLUMNS = (
    "id, canonical_id, law_number, title_ar, title_en, year, instrument_type, authority_rank,"
    " issuing_authority, status, entry_into_force_date, end_of_application_date,"
    " implementing_entities, clearance_level, summary_ar, summary_en, superseded_by_law_id,"
    " aggregate_version"
)
_SQLITE_LAW_COLUMNS = f"{_LAW_COLUMNS}, domains_json, keywords_json, aliases_json"
_PG_LAW_COLUMNS = f"{_LAW_COLUMNS}, scope, keywords, aliases"
_VERSION_COLUMNS = (
    "law_id, article_number, version, title_ar, title_en, text_ar, text_en, status,"
    " effective_from, effective_to, enacted_by_law_id, superseded_by_law_id, amendment_note,"
    " content_hash"
)
_SUSPENSION_COLUMNS = "law_id, effective_from, effective_to, acting_law_id, reason"
_RELATION_COLUMNS = (
    "source_law_id, target_law_id, relation_type, effective_date, target_articles, note"
)
_ALIAS_COLUMNS = "normalized_alias, law_id, raw_alias"
_EVENT_COLUMNS = (
    "seq, event_id, law_id, event_type, occurred_at, effective_date, actor_id, from_status,"
    " to_status, acting_law_id, article_number, article_version, implementing_entities, reason,"
    " {metadata}, prev_hash, event_hash"
)
_SQLITE_EVENT_COLUMNS = _EVENT_COLUMNS.format(metadata="metadata_json")
_PG_EVENT_COLUMNS = _EVENT_COLUMNS.format(metadata="metadata")


# ── Value conversion ─────────────────────────────────────────────────────────


def _to_sqlite(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=isinstance(value, dict))
    return value


def _columns(names: str) -> list[str]:
    return [name.strip() for name in names.split(",")]


def _insert_sqlite(
    conn: sqlite3.Connection, table: str, names: str, rows: Iterable[Sequence[Any]], verb: str = "INSERT"
) -> None:
    marks = ", ".join("?" for _ in _columns(names))
    conn.executemany(
        f"{verb} INTO {table} ({names}) VALUES ({marks})",
        ([_to_sqlite(v) for v in row] for row in rows),
    )


def _insert_postgres(cur: Any, table: str, names: str, rows: Sequence[Sequence[Any]]) -> None:
    from psycopg2.extras import execute_values

    if rows:
        execute_values(cur, f"INSERT INTO {table} ({names}) VALUES %s", rows, page_size=500)


def _select(cur: Any, sql: str, params: Sequence[Any] = ()) -> list[tuple[Any, ...]]:
    cur.execute(sql, params)
    return cur.fetchall()


# ── PostgreSQL schema and first load ─────────────────────────────────────────


def _is_migrated(cur: Any) -> bool:
    rows = _select(
        cur,
        """
        SELECT count(*) FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND (table_name, column_name) IN (('laws', 'aliases'), ('law_lifecycle_events', 'seq'))
        """,
    )
    return rows[0][0] == 2


def _refuse_foreign_database(cur: Any) -> None:
    """Never create tables beside another application's data."""
    tables = [
        r[0]
        for r in _select(
            cur, "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() ORDER BY 1"
        )
    ]
    if tables and "law_lifecycle_events" not in tables:
        raise RuntimeError(
            "The Postgres database already holds other tables "
            f"({', '.join(tables[:5])}). Give the law service an empty database of its own."
        )


def apply_postgres_migrations(conn: Any, migrations_dir: Path) -> None:
    """Apply the numbered `.sql` migrations in order, all or nothing."""
    files = sorted(migrations_dir.glob("[0-9]*.sql"))
    if not files:
        raise FileNotFoundError(f"No SQL migrations found in {migrations_dir}")
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (LEDGER_ADVISORY_LOCK_KEY,))
        for path in files:
            cur.execute(path.read_text(encoding="utf-8"))
    conn.commit()


def _sqlite_law_to_postgres(row: sqlite3.Row) -> list[Any]:
    values = {name: row[name] for name in _columns(_LAW_COLUMNS)}
    values["implementing_entities"] = json.loads(row["implementing_entities"] or "[]")
    domains = json.loads(row["domains_json"] or "[]") or ["general"]
    return [
        *values.values(),
        domains,
        row["keywords_json"],
        row["aliases_json"],
        domains[0],
        issuer_type_for_instrument(map_instrument_type(row["instrument_type"])),
    ]


def seed_postgres(conn: Any, baseline_path: Path) -> int:
    """Copy the whole SQLite baseline into an empty PostgreSQL database in one transaction."""
    from psycopg2.extras import execute_values

    source = sqlite3.connect(f"file:{baseline_path.resolve()}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (LEDGER_ADVISORY_LOCK_KEY,))
            laws, events = _select(
                cur,
                "SELECT (SELECT count(*) FROM laws), (SELECT count(*) FROM law_lifecycle_events)",
            )[0]
            if events:
                return 0  # another instance finished the first load
            if laws:
                raise RuntimeError(
                    f"The Postgres database holds {laws} laws but no audit events, so it was not "
                    "written by this service. Use an empty database."
                )

            def rows(table: str, names: str, order: str) -> list[tuple[Any, ...]]:
                return [
                    tuple(r) for r in source.execute(f"SELECT {names} FROM {table} ORDER BY {order}")
                ]

            law_rows = [
                _sqlite_law_to_postgres(r)
                for r in source.execute(f"SELECT {_SQLITE_LAW_COLUMNS} FROM laws ORDER BY id")
            ]
            placeholders = {
                "status": "%s::law_status_enum",
                "keywords": "%s::jsonb",
                "aliases": "%s::jsonb",
                "issuer_type": "%s::issuer_type_enum",
            }
            names = f"{_PG_LAW_COLUMNS}, domain, issuer_type"
            template = ", ".join(placeholders.get(n, "%s") for n in _columns(names))
            execute_values(
                cur, f"INSERT INTO laws ({names}) VALUES %s", law_rows, f"({template})", page_size=500
            )
            _insert_postgres(
                cur, "law_suspensions", _SUSPENSION_COLUMNS,
                rows("law_suspensions", _SUSPENSION_COLUMNS, "id"),
            )
            _insert_postgres(
                cur, "law_articles", "law_id, article_number",
                rows("law_articles", "law_id, article_number", "law_id, article_number"),
            )
            _insert_postgres(
                cur, "law_article_versions", _VERSION_COLUMNS,
                rows("law_article_versions", _VERSION_COLUMNS, "law_id, article_number, version"),
            )
            _insert_postgres(
                cur, "law_relations", _RELATION_COLUMNS,
                [
                    (*r[:4], json.loads(r[4]), r[5])
                    for r in rows("law_relations", _RELATION_COLUMNS, "source_law_id, target_law_id")
                ],
            )
            _insert_postgres(
                cur, "law_aliases", _ALIAS_COLUMNS,
                rows("law_aliases", _ALIAS_COLUMNS, "normalized_alias"),
            )
            _insert_postgres(
                cur, "law_lifecycle_events", _PG_EVENT_COLUMNS,
                [
                    (*r[:12], json.loads(r[12]), *r[13:])
                    for r in rows("law_lifecycle_events", _SQLITE_EVENT_COLUMNS, "seq")
                ],
            )
        conn.commit()
        return len(law_rows)
    except BaseException:
        conn.rollback()
        raise
    finally:
        source.close()


# ── Mirror ───────────────────────────────────────────────────────────────────


class PostgresMirror:
    """Keeps a local SQLite copy in step with the PostgreSQL ledger."""

    def __init__(
        self,
        connect: Callable[[], Any],
        *,
        baseline_path: Path,
        mirror_path: Path,
        migrations_dir: Path,
    ) -> None:
        self._connect = connect
        self._baseline = baseline_path
        self._path = mirror_path
        self._migrations_dir = migrations_dir
        self._lock = threading.Lock()
        self._stale = False

    def read_uow(self) -> UnitOfWorkPort:
        """Open a read on the mirror, first catching up if an earlier copy failed."""
        if self._stale:
            self.sync()
        return SqliteUnitOfWork(self._path, read_only=True)

    def start(self) -> set[str]:
        """Prepare both databases. Returns the laws that differ from the baseline."""
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                role, database = _select(cur, "SELECT current_user, current_database()")[0]
                _log.warning("Connected to Postgres database %s as %s", database, role)
                _refuse_foreign_database(cur)
                migrated = _is_migrated(cur)
            conn.rollback()
            if not migrated:
                apply_postgres_migrations(conn, self._migrations_dir)
            with conn.cursor() as cur:
                empty = not _select(cur, "SELECT 1 FROM law_lifecycle_events LIMIT 1")
            conn.rollback()
            if empty:
                count = seed_postgres(conn, self._baseline)
                _log.warning("Loaded %d laws into the empty Postgres database", count)
        finally:
            conn.close()

        self._remove_mirror()
        shutil.copyfile(self._baseline, self._path)
        self._enable_wal()
        try:
            return self.sync()
        except AuditChainTamperError:
            # Postgres is the authority: when its history differs from the baseline, copy all of it
            _log.warning("Postgres history differs from the bundled laws; rebuilding the local copy")
            self._remove_mirror()
            init_sqlite_database(self._path).close()
            self._enable_wal()
            return self.sync()

    def refresh_after_write(self) -> None:
        """Copy a committed change. A failure never hides the commit; the next read retries."""
        self._stale = True
        try:
            self.sync()
        except Exception:
            _log.exception("Local copy not updated after a committed change; the next read retries")

    def sync(self) -> set[str]:
        """Copy every law with a ledger event the mirror has not seen. Returns those law IDs."""
        with self._lock:
            remote = self._connect()
            local = sqlite3.connect(self._path, isolation_level=None, timeout=60)
            try:
                remote.set_session(isolation_level="REPEATABLE READ", readonly=True)
                with remote.cursor() as cur:
                    changed = self._copy_changes(cur, local)
            finally:
                local.close()
                remote.close()
            self._stale = False
            return changed

    def _copy_changes(self, cur: Any, local: sqlite3.Connection) -> set[str]:
        tip = local.execute(
            "SELECT seq, event_hash FROM law_lifecycle_events ORDER BY seq DESC LIMIT 1"
        ).fetchone() or (0, "")
        if tip[0]:
            known = _select(
                cur, "SELECT event_hash FROM law_lifecycle_events WHERE seq = %s", (tip[0],)
            )
            if not known or known[0][0].strip() != tip[1]:
                raise AuditChainTamperError(
                    f"Local copy and Postgres disagree on ledger event {tip[0]}"
                )

        events = _select(
            cur,
            f"SELECT {_PG_EVENT_COLUMNS} FROM law_lifecycle_events WHERE seq > %s ORDER BY seq",
            (tip[0],),
        )
        if not events:
            return set()
        law_ids = sorted({row[2] for row in events})

        def of_laws(table: str, names: str, order: str) -> list[tuple[Any, ...]]:
            return _select(
                cur, f"SELECT {names} FROM {table} WHERE law_id = ANY(%s) ORDER BY {order}", (law_ids,)
            )

        laws = _select(
            cur, f"SELECT {_PG_LAW_COLUMNS} FROM laws WHERE id = ANY(%s) ORDER BY id", (law_ids,)
        )
        relations = _select(
            cur,
            f"SELECT {_RELATION_COLUMNS} FROM law_relations"
            " WHERE source_law_id = ANY(%s) OR target_law_id = ANY(%s)",
            (law_ids, law_ids),
        )

        local.execute("BEGIN IMMEDIATE")
        try:
            one_each = [(law_id,) for law_id in law_ids]
            for table in ("law_aliases", "law_suspensions", "law_article_versions", "law_articles"):
                local.executemany(f"DELETE FROM {table} WHERE law_id = ?", one_each)
            local.executemany(
                "DELETE FROM law_relations WHERE source_law_id = ? OR target_law_id = ?",
                [(law_id, law_id) for law_id in law_ids],
            )
            local.executemany("DELETE FROM laws WHERE id = ?", one_each)

            _insert_sqlite(
                local, "laws", _SQLITE_LAW_COLUMNS, [(*r[:-1], r[-1] or []) for r in laws]
            )
            _insert_sqlite(
                local, "law_suspensions", _SUSPENSION_COLUMNS,
                of_laws("law_suspensions", _SUSPENSION_COLUMNS, "id"),
            )
            versions = of_laws(
                "law_article_versions", _VERSION_COLUMNS, "law_id, article_number, version"
            )
            _insert_sqlite(
                local, "law_articles", "law_id, article_number", dict.fromkeys(r[:2] for r in versions)
            )
            _insert_sqlite(local, "law_article_versions", _VERSION_COLUMNS, versions)
            _insert_sqlite(local, "law_relations", _RELATION_COLUMNS, relations)
            _insert_sqlite(
                local, "law_aliases", _ALIAS_COLUMNS,
                of_laws("law_aliases", _ALIAS_COLUMNS, "normalized_alias"),
                verb="INSERT OR REPLACE",
            )
            _insert_sqlite(local, "law_lifecycle_events", _SQLITE_EVENT_COLUMNS, events)
            local.execute("COMMIT")
        except BaseException:
            local.execute("ROLLBACK")
            raise
        return set(law_ids)

    def _enable_wal(self) -> None:
        # Readers keep working while a change is copied in
        conn = sqlite3.connect(self._path)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.close()

    def _remove_mirror(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{self._path}{suffix}").unlink(missing_ok=True)


def mirror_path_for(baseline_path: Path) -> Path:
    """The mirror lives beside the baseline, which is never modified."""
    return baseline_path.with_suffix(".mirror.sqlite")


__all__ = [
    "PostgresMirror",
    "apply_postgres_migrations",
    "mirror_path_for",
    "seed_postgres",
]
