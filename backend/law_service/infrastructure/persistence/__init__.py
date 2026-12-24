"""Persistence adapters (SQLite + PostgreSQL) and Unit of Work implementations."""
from __future__ import annotations

from law_service.infrastructure.persistence.mappers import (
    build_aliases_for_law,
    map_instrument_type,
    map_law_status,
    normalize_alias_key,
    row_to_article_version,
    row_to_lifecycle_event,
    row_to_relation,
    rows_to_law,
)
from law_service.infrastructure.persistence.postgres_mirror import (
    PostgresMirror,
    mirror_path_for,
)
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
from law_service.infrastructure.persistence.uow import (
    PostgresUnitOfWork,
    SqliteUnitOfWork,
    init_sqlite_database,
)

__all__ = [
    "PostgresAuditLedger",
    "PostgresLawRepository",
    "PostgresMirror",
    "PostgresRelationRepository",
    "PostgresUnitOfWork",
    "SqliteAuditLedger",
    "SqliteLawRepository",
    "SqliteRelationRepository",
    "SqliteUnitOfWork",
    "apply_sqlite_schema",
    "build_aliases_for_law",
    "init_sqlite_database",
    "map_instrument_type",
    "map_law_status",
    "mirror_path_for",
    "normalize_alias_key",
    "row_to_article_version",
    "row_to_lifecycle_event",
    "row_to_relation",
    "rows_to_law",
]
