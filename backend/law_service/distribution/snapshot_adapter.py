"""Air-gapped read-only `NationalLawPort` adapter over a cryptographically verified snapshot bundle."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional, Sequence

from law_service.application import LawQueryService
from law_service.distribution.manifest import (
    EMBEDDINGS_FILENAME,
    LAWS_DB_FILENAME,
    ReleaseManifest,
)
from law_service.distribution.verifier import verify_snapshot_bundle
from law_service.domain import (
    ArticleVersion,
    ChangeFeedPage,
    CitationRef,
    ConsolidatedLawView,
    ConsumerPrincipal,
    EmbeddingPort,
    ImpactCheckResult,
    LawHistoryView,
    LawSearchFilter,
    LawSearchHit,
    NationalLawPort,
    UnauthorizedActionError,
)
from law_service.infrastructure.persistence import SqliteUnitOfWork
from law_service.infrastructure.retrieval import (
    DeterministicHashEmbedder,
    NumpyVectorSearchAdapter,
    SqliteFtsSearchAdapter,
)


class SnapshotNationalLawAdapter(NationalLawPort):
    """Offline air-gapped implementation of `NationalLawPort` with zero network I/O.

    Refuses to load unless Ed25519 signature, file SHA-256 digests, and WORM hash-chain pass.
    """

    def __init__(
        self,
        *,
        snapshot_dir: Path,
        manifest: ReleaseManifest,
        query_service: LawQueryService,
    ) -> None:
        self._snapshot_dir = snapshot_dir
        self._manifest = manifest
        self._query_service = query_service

    @property
    def snapshot_dir(self) -> Path:
        return self._snapshot_dir

    @property
    def manifest(self) -> ReleaseManifest:
        return self._manifest

    def open_readonly_uow(self) -> SqliteUnitOfWork:
        """Return a kernel/SQLite URI `mode=ro` read-only UnitOfWork on `laws.sqlite`."""
        return SqliteUnitOfWork(self._snapshot_dir / LAWS_DB_FILENAME, read_only=True)

    def mutate_forbidden(self, action: str = "write") -> None:
        raise UnauthorizedActionError(
            f"Air-gapped SnapshotNationalLawAdapter is strictly read-only ('{action}' forbidden)"
        )

    @classmethod
    def load(
        cls,
        snapshot_dir: str | Path,
        *,
        public_key_path: Optional[str | Path] = None,
        public_key_pem: Optional[bytes | str] = None,
        embedder: Optional[EmbeddingPort] = None,
    ) -> "SnapshotNationalLawAdapter":
        """Verify Ed25519 signature + SHA-256 digests + WORM ledger, then open read-only adapter."""
        bundle_dir = Path(snapshot_dir).resolve()
        manifest = verify_snapshot_bundle(
            bundle_dir,
            public_key_pem=public_key_pem,
            public_key_path=public_key_path,
        )

        db_path = bundle_dir / LAWS_DB_FILENAME
        npz_path = bundle_dir / EMBEDDINGS_FILENAME

        ro_uow_factory = lambda: SqliteUnitOfWork(db_path, read_only=True)
        lexical = SqliteFtsSearchAdapter(ro_uow_factory)
        vectors = NumpyVectorSearchAdapter.load_npz(npz_path)
        resolved_embedder = embedder or DeterministicHashEmbedder(
            dimension=manifest.embedding_dimension
        )

        query_service = LawQueryService(
            ro_uow_factory,
            lexical_search=lexical,
            vector_search=vectors,
            embedder=resolved_embedder,
        )
        return cls(
            snapshot_dir=bundle_dir,
            manifest=manifest,
            query_service=query_service,
        )

    # ── NationalLawPort Read-Only Delegation ─────────────────────────────────

    def search_laws(
        self,
        search_filter: LawSearchFilter,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[LawSearchHit]:
        return self._query_service.search_laws(search_filter, principal=principal)

    def get_law_as_of(
        self,
        law_id: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ConsolidatedLawView]:
        return self._query_service.get_law_as_of(
            law_id,
            as_of_date=as_of_date,
            principal=principal,
        )

    def get_article_as_of(
        self,
        law_id: str,
        article_number: str,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[ArticleVersion]:
        return self._query_service.get_article_as_of(
            law_id,
            article_number,
            as_of_date=as_of_date,
            principal=principal,
        )

    def get_law_history(
        self,
        law_id: str,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> Optional[LawHistoryView]:
        return self._query_service.get_law_history(law_id, principal=principal)

    def verify_citation(
        self,
        ref: CitationRef,
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ImpactCheckResult:
        return self._query_service.verify_citation(
            ref,
            as_of_date=as_of_date,
            principal=principal,
        )

    def check_citation_impacts(
        self,
        refs: Sequence[CitationRef],
        as_of_date: Optional[date] = None,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> list[ImpactCheckResult]:
        return self._query_service.check_citation_impacts(
            refs,
            as_of_date=as_of_date,
            principal=principal,
        )

    def list_changes_since(
        self,
        since_seq: int = 0,
        *,
        entity_id: Optional[str] = None,
        limit: int = 100,
        principal: Optional[ConsumerPrincipal] = None,
    ) -> ChangeFeedPage:
        return self._query_service.list_changes_since(
            since_seq,
            entity_id=entity_id,
            limit=limit,
            principal=principal,
        )
