"""Transactional Unit of Work implementations for SQLite (dev & air-gapped snapshots) and PostgreSQL."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from types import TracebackType
from typing import Any, Callable, Optional, Type
from urllib.parse import quote

from law_service.domain import UnauthorizedActionError, UnitOfWorkPort
from law_service.infrastructure.persistence.postgres_repo import (
    PostgresAuditLedger,
    PostgresLawRepository,
    PostgresRelationRepository,
)
from law_service.infrastructure.persistence.sqlite_repo import (
    SqliteAuditLedger,
    SqliteLawRepository,
    SqliteRelationRepository,
    apply_sqlite_schema,
)


def init_sqlite_database(db_path: str | Path) -> sqlite3.Connection:
    """Create or open a SQLite file (or ':memory:') with `schema_sqlite.sql` initialized."""
    target = str(db_path)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    apply_sqlite_schema(conn)
    return conn


class SqliteUnitOfWork(UnitOfWorkPort):
    """ACID Unit of Work over SQLite supporting both mutable authority DBs and `read_only=True` snapshots."""

    def __init__(
        self,
        db_path: Optional[str | Path] = None,
        *,
        connection: Optional[sqlite3.Connection] = None,
        read_only: bool = False,
        initialize_schema: bool = False,
    ) -> None:
        if db_path is None and connection is None:
            raise ValueError("Provide either `db_path` or an existing `connection`")
        self._db_path = Path(db_path) if db_path is not None and str(db_path) != ":memory:" else db_path
        self._external_conn = connection
        self._owns_conn = connection is None
        self._read_only = read_only
        self._initialize_schema = initialize_schema and not read_only
        self._conn: Optional[sqlite3.Connection] = None
        self._committed = False

    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SqliteUnitOfWork has no active connection outside context manager")
        return self._conn

    def __enter__(self) -> "SqliteUnitOfWork":
        if self._external_conn is not None:
            self._conn = self._external_conn
            self._conn.row_factory = sqlite3.Row
        else:
            assert self._db_path is not None
            if self._read_only:
                abs_path = Path(self._db_path).resolve()
                uri = f"file:{quote(str(abs_path))}?mode=ro"
                self._conn = sqlite3.connect(uri, uri=True, isolation_level=None)
            else:
                if str(self._db_path) != ":memory:":
                    Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(str(self._db_path), isolation_level=None)
            self._conn.row_factory = sqlite3.Row
            if not self._read_only:
                self._conn.execute("PRAGMA foreign_keys = ON")

        if self._initialize_schema and not self._read_only:
            apply_sqlite_schema(self._conn)

        self._committed = False
        if not self._conn.in_transaction:
            self._conn.execute("BEGIN")

        self.ledger = SqliteAuditLedger(self._conn)
        self.laws = SqliteLawRepository(self._conn, ledger=self.ledger)
        self.relations = SqliteRelationRepository(self._conn)
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        try:
            if exc_type is not None or not self._committed:
                self.rollback()
        finally:
            if self._owns_conn and self._conn is not None:
                self._conn.close()
                self._conn = None

    def commit(self) -> None:
        if self._read_only:
            raise UnauthorizedActionError("Cannot commit mutations on a read-only snapshot UnitOfWork")
        if self._conn is not None and self._conn.in_transaction:
            self._conn.execute("COMMIT")
        self._committed = True

    def rollback(self) -> None:
        if self._conn is not None and self._conn.in_transaction:
            self._conn.execute("ROLLBACK")


class PostgresUnitOfWork(UnitOfWorkPort):
    """ACID Unit of Work over PostgreSQL (`psycopg2` connection or pool factory).

    Writers run one at a time: the lock is taken before a law is read, so two simultaneous
    changes to one law cannot overwrite each other. `read_only=True` takes no lock.
    """

    def __init__(
        self,
        postgres_url: Optional[str] = None,
        *,
        connection_factory: Optional[Callable[[], Any]] = None,
        release_connection: Optional[Callable[[Any], None]] = None,
        read_only: bool = False,
    ) -> None:
        if not postgres_url and connection_factory is None:
            raise ValueError("Provide either `postgres_url` or `connection_factory`")
        self._postgres_url = (postgres_url or "").strip()
        self._connection_factory = connection_factory
        self._release_connection = release_connection
        self._read_only = read_only
        self._conn: Any = None
        self._committed = False

    def __enter__(self) -> "PostgresUnitOfWork":
        if self._connection_factory is not None:
            self._conn = self._connection_factory()
        else:
            import psycopg2

            self._conn = psycopg2.connect(self._postgres_url)
        self._conn.autocommit = False
        self._committed = False

        self.ledger = PostgresAuditLedger(self._conn)
        self.laws = PostgresLawRepository(self._conn, ledger=self.ledger)
        self.relations = PostgresRelationRepository(self._conn)
        if not self._read_only:
            try:
                self.ledger.lock_for_write()
            except BaseException as exc:
                self.__exit__(type(exc), exc, exc.__traceback__)
                raise
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        try:
            if exc_type is not None or not self._committed:
                self.rollback()
        finally:
            if self._conn is not None:
                if self._release_connection is not None:
                    self._release_connection(self._conn)
                else:
                    self._conn.close()
                self._conn = None

    def commit(self) -> None:
        if self._read_only:
            raise UnauthorizedActionError("Cannot commit mutations on a read-only UnitOfWork")
        if self._conn is not None:
            self._conn.commit()
        self._committed = True

    def rollback(self) -> None:
        if self._conn is not None:
            self._conn.rollback()
