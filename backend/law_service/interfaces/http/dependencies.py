"""FastAPI dependencies and runtime container wiring for `national-law-service`."""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from fastapi import Header, HTTPException, Request

from law_service.application import (
    DashboardQueryService,
    LawCommandService,
    LawQueryService,
)
from law_service.domain import ConsumerPrincipal, Law, UnitOfWorkPort
from law_service.infrastructure.persistence import (
    PostgresMirror,
    PostgresUnitOfWork,
    SqliteUnitOfWork,
    init_sqlite_database,
    mirror_path_for,
)
from law_service.infrastructure.published_corpus import load_published_vectors
from law_service.infrastructure.retrieval import (
    DeterministicHashEmbedder,
    NumpyVectorSearchAdapter,
    PostgresFtsSearchAdapter,
    QdrantVectorSearchAdapter,
    SqliteFtsSearchAdapter,
)
from law_service.interfaces.http.auth import AuthError, ConsumerAuthRegistry


@dataclass
class LawServiceContainer:
    """Dependency container shared across HTTP routes and readiness probes."""

    uow_factory: Callable[[], UnitOfWorkPort]
    read_uow_factory: Callable[[], UnitOfWorkPort]
    query_service: LawQueryService
    command_service: LawCommandService
    auth_registry: ConsumerAuthRegistry
    dashboard_service: DashboardQueryService
    backend_kind: str = "sqlite"

    def check_ready(self) -> tuple[bool, dict[str, str]]:
        try:
            with self.read_uow_factory() as uow:
                tip_seq, tip_hash = uow.ledger.get_tip()
            return (
                True,
                {
                    "backend": self.backend_kind,
                    "ledger_tip_seq": str(tip_seq),
                    "ledger_tip_hash": tip_hash,
                },
            )
        except Exception as exc:
            return (False, {"backend": self.backend_kind, "error": str(exc)})

    def get_latest_release_row(self) -> Optional[dict]:
        """Fetch newest snapshot release metadata if recorded, alongside current ledger tip."""
        with self.read_uow_factory() as uow:
            tip_seq, tip_hash = uow.ledger.get_tip()
            row_dict: Optional[dict] = None
            conn = getattr(uow, "connection", None) or getattr(uow, "_conn", None)
            if isinstance(conn, sqlite3.Connection):
                row = conn.execute(
                    "SELECT * FROM snapshot_releases ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                if row is not None:
                    row_dict = dict(row)
            elif conn is not None:
                import psycopg2.extras

                with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                    cur.execute(
                        "SELECT * FROM snapshot_releases ORDER BY created_at DESC LIMIT 1"
                    )
                    row = cur.fetchone()
                    if row is not None:
                        row_dict = dict(row)

            return {
                "tip_seq": tip_seq,
                "tip_hash": tip_hash,
                "release": row_dict,
            }


def build_sqlite_container(
    db_path: str | Path,
    *,
    auth_registry: Optional[ConsumerAuthRegistry] = None,
) -> LawServiceContainer:
    """Create a self-contained SQLite + FTS5 + NumPy vector `LawServiceContainer`."""
    init_sqlite_database(db_path).close()
    read_factory = lambda: SqliteUnitOfWork(db_path, read_only=True)
    embedder, vectors = _load_vectors(read_factory)
    return _sqlite_backed_container(
        read_factory=read_factory,
        write_factory=lambda: SqliteUnitOfWork(db_path),
        embedder=embedder,
        vectors=vectors,
        on_law_mutated=lambda law: vectors.index_law(law, embedder),
        auth_registry=auth_registry,
        backend_kind="sqlite",
    )


def build_mirrored_container(
    postgres_url: str,
    baseline_path: str | Path,
    *,
    migrations_dir: str | Path,
    auth_registry: Optional[ConsumerAuthRegistry] = None,
) -> LawServiceContainer:
    """Write to Postgres and read from a local copy of it (see `PostgresMirror`).

    An empty Postgres database is first loaded with the baseline laws.
    """
    import psycopg2

    def connect():
        return psycopg2.connect(postgres_url, connect_timeout=30)

    baseline = Path(baseline_path)
    if not baseline.is_file():
        raise FileNotFoundError(f"Baseline law database not found: {baseline}")
    mirror = PostgresMirror(
        connect,
        baseline_path=baseline,
        mirror_path=mirror_path_for(baseline),
        migrations_dir=Path(migrations_dir),
    )
    changed = mirror.start()

    # The prebuilt vectors describe the baseline, so only laws changed since then are embedded again
    embedder, vectors = _load_vectors(lambda: SqliteUnitOfWork(baseline, read_only=True))
    with mirror.read_uow() as uow:
        for law_id in sorted(changed):
            law = uow.laws.get_by_id(law_id)
            if law is not None:
                vectors.index_law(law, embedder)

    def on_law_mutated(law: Law) -> None:
        mirror.refresh_after_write()
        vectors.index_law(law, embedder)

    return _sqlite_backed_container(
        read_factory=mirror.read_uow,
        write_factory=lambda: PostgresUnitOfWork(connection_factory=connect),
        embedder=embedder,
        vectors=vectors,
        on_law_mutated=on_law_mutated,
        auth_registry=auth_registry,
        backend_kind="postgres-mirrored",
    )


def _load_vectors(
    read_factory: Callable[[], UnitOfWorkPort],
) -> tuple[DeterministicHashEmbedder, NumpyVectorSearchAdapter]:
    embedder = DeterministicHashEmbedder(dimension=128)
    # Use the prebuilt vector index when it matches the laws; otherwise build it from the stored laws
    with read_factory() as uow:
        vectors = load_published_vectors(
            os.getenv("LAW_SERVICE_VECTORS_PATH"), ledger_tip=uow.ledger.get_tip()
        )
        if vectors is None:
            vectors = NumpyVectorSearchAdapter(dimension=embedder.dimension)
            for existing_law in uow.laws.list_laws(include_drafts=False, limit=10_000):
                vectors.index_law(existing_law, embedder)
    return embedder, vectors


def _sqlite_backed_container(
    *,
    read_factory: Callable[[], UnitOfWorkPort],
    write_factory: Callable[[], UnitOfWorkPort],
    embedder: DeterministicHashEmbedder,
    vectors: NumpyVectorSearchAdapter,
    on_law_mutated: Callable[[Law], None],
    auth_registry: Optional[ConsumerAuthRegistry],
    backend_kind: str,
) -> LawServiceContainer:
    lexical = SqliteFtsSearchAdapter(read_factory)
    query_service = LawQueryService(
        read_factory,
        lexical_search=lexical,
        vector_search=vectors,
        embedder=embedder,
    )
    command_service = LawCommandService(write_factory, on_law_mutated=on_law_mutated)
    dashboard_service = DashboardQueryService(read_factory, cache_laws=True)
    registry = auth_registry or ConsumerAuthRegistry.from_yaml()
    return LawServiceContainer(
        uow_factory=write_factory,
        read_uow_factory=read_factory,
        query_service=query_service,
        command_service=command_service,
        auth_registry=registry,
        dashboard_service=dashboard_service,
        backend_kind=backend_kind,
    )


def build_postgres_container(
    postgres_url: str,
    *,
    qdrant_url: Optional[str] = None,
    embed_base_url: Optional[str] = None,
    auth_registry: Optional[ConsumerAuthRegistry] = None,
) -> LawServiceContainer:
    """Create a production Postgres (+ optional Qdrant) `LawServiceContainer`."""
    import psycopg2

    def _conn_factory():
        return psycopg2.connect(postgres_url)

    uow_factory = lambda: PostgresUnitOfWork(postgres_url)
    read_uow_factory = lambda: PostgresUnitOfWork(postgres_url, read_only=True)
    lexical = PostgresFtsSearchAdapter(_conn_factory)
    vector_search = QdrantVectorSearchAdapter(qdrant_url) if qdrant_url else None
    embedder = None
    if embed_base_url:
        from law_service.infrastructure.retrieval import HttpEmbedderAdapter

        embedder = HttpEmbedderAdapter(embed_base_url)

    query_service = LawQueryService(
        read_uow_factory,
        lexical_search=lexical,
        vector_search=vector_search,
        embedder=embedder,
    )
    command_service = LawCommandService(uow_factory)
    dashboard_service = DashboardQueryService(read_uow_factory)
    registry = auth_registry or ConsumerAuthRegistry.from_yaml()
    return LawServiceContainer(
        uow_factory=uow_factory,
        read_uow_factory=read_uow_factory,
        query_service=query_service,
        command_service=command_service,
        auth_registry=registry,
        dashboard_service=dashboard_service,
        backend_kind="postgres",
    )


def get_container(request: Request) -> LawServiceContainer:
    return request.app.state.container


def get_read_principal(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> ConsumerPrincipal:
    container = get_container(request)
    try:
        return container.auth_registry.resolve_principal(
            x_api_key=x_api_key,
            authorization=authorization,
            require_authenticated=False,
        )
    except AuthError as exc:
        raise HTTPException(
            status_code=401,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_write_principal(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> ConsumerPrincipal:
    container = get_container(request)
    try:
        return container.auth_registry.resolve_principal(
            x_api_key=x_api_key,
            authorization=authorization,
            require_authenticated=True,
        )
    except AuthError as exc:
        raise HTTPException(
            status_code=401,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
