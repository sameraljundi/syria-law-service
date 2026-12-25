"""Deterministic signed offline snapshot bundle exporter (`laws.sqlite` + `embeddings.npz` + Ed25519)."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from law_service.distribution.manifest import (
    EMBEDDINGS_FILENAME,
    LAWS_DB_FILENAME,
    MANIFEST_FILENAME,
    SIGNATURE_FILENAME,
    SNAPSHOT_SCHEMA_VERSION,
    ReleaseManifest,
    SnapshotArtifactEntry,
    SnapshotIntegrityError,
    stream_file_sha256,
)
from law_service.distribution.signer import (
    compute_signer_key_id,
    derive_public_key_pem,
    sign_manifest_bytes,
)
from law_service.domain import (
    GENESIS_HASH,
    ClearanceLevel,
    EmbeddingPort,
    UnitOfWorkPort,
    verify_event_chain,
)
from law_service.infrastructure.persistence import (
    SqliteAuditLedger,
    SqliteLawRepository,
    SqliteRelationRepository,
    init_sqlite_database,
)
from law_service.infrastructure.retrieval import (
    DeterministicHashEmbedder,
    NumpyVectorSearchAdapter,
)


@dataclass(frozen=True)
class BuiltSnapshotBundle:
    """Summary receipt returned when `SnapshotBuilder.build` completes."""

    output_dir: Path
    manifest: ReleaseManifest
    manifest_sha256: str
    signature_ed25519: Optional[str]


def _is_release_recorded(uow: UnitOfWorkPort, release_id: str) -> bool:
    conn = getattr(uow, "connection", None) or getattr(uow, "_conn", None)
    if isinstance(conn, sqlite3.Connection):
        row = conn.execute(
            "SELECT 1 FROM snapshot_releases WHERE release_id = ?", (release_id,)
        ).fetchone()
        return row is not None
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM snapshot_releases WHERE release_id = %s", (release_id,))
            return cur.fetchone() is not None
    return False


class SnapshotBuilder:
    """Exports a verified, read-only air-gapped bundle from any `UnitOfWorkPort`, signed or ready to sign."""

    def __init__(
        self,
        source_uow_factory: Callable[[], UnitOfWorkPort],
        *,
        embedder: Optional[EmbeddingPort] = None,
        embedding_dimension: int = 128,
    ) -> None:
        self._source_uow_factory = source_uow_factory
        self._embedder = embedder or DeterministicHashEmbedder(dimension=embedding_dimension)
        self._dimension = embedding_dimension

    def build(
        self,
        *,
        output_dir: str | Path,
        release_id: str,
        private_key_pem: Optional[bytes | str] = None,
        private_key_password: Optional[bytes] = None,
        public_key_pem: Optional[bytes | str] = None,
        max_clearance: ClearanceLevel = ClearanceLevel.GOV_INTERNAL,
        generated_at: Optional[datetime] = None,
        record_release_in_source: bool = False,
    ) -> BuiltSnapshotBundle:
        """Build a bundle, signed with `private_key_pem`, or unsigned for the holder of `public_key_pem`.

        An unsigned bundle has no signature file and is refused by every consumer until
        `sign_snapshot_bundle` has signed it.
        """
        if (private_key_pem is None) == (public_key_pem is None):
            raise ValueError("Supply exactly one of private_key_pem or public_key_pem")
        if private_key_pem is None and record_release_in_source:
            raise ValueError("Cannot record an unsigned release in the source database")
        # Resolve the key first, so a wrong key or password leaves an existing bundle untouched
        pub_pem = (
            derive_public_key_pem(private_key_pem, private_key_password)
            if private_key_pem is not None
            else public_key_pem
        )
        signer_key_id = compute_signer_key_id(pub_pem)

        out_path = Path(output_dir)
        db_target = out_path / LAWS_DB_FILENAME
        npz_target = out_path / EMBEDDINGS_FILENAME
        manifest_target = out_path / MANIFEST_FILENAME
        sig_target = out_path / SIGNATURE_FILENAME

        # A release that was handed out is evidence of what the law said, so it is never replaced
        for existing in (db_target, npz_target, manifest_target, sig_target):
            if existing.exists():
                raise SnapshotIntegrityError(
                    f"{out_path} already holds a release ({existing.name}); use a new folder"
                )

        # 1. Read and cryptographically verify source state before exporting
        with self._source_uow_factory() as src_uow:
            if _is_release_recorded(src_uow, release_id.strip()):
                raise SnapshotIntegrityError(
                    f"Release ID {release_id.strip()!r} was already used; choose a new one"
                )
            tip_seq, tip_hash = src_uow.ledger.get_tip()
            all_events = (
                src_uow.ledger.list_events_since(0, limit=max(1, tip_seq))
                if tip_seq > 0
                else []
            )
            if all_events:
                verify_event_chain(
                    all_events,
                    expected_start_seq=1,
                    expected_start_prev_hash=GENESIS_HASH,
                )

            # Never include DRAFT laws or documents exceeding `max_clearance`
            published_laws = [
                law
                for law in src_uow.laws.list_laws(include_drafts=False, limit=100_000)
                if int(law.clearance_level) <= int(max_clearance)
            ]
            published_ids = {law.id.value for law in published_laws}
            graph = src_uow.relations.load_graph()
            exported_relations = [
                rel
                for rel in graph.all_relations()
                if rel.source_law_id in published_ids or rel.target_law_id in published_ids
            ]

        out_path.mkdir(parents=True, exist_ok=True)

        # 2. Populate standalone `laws.sqlite` and compact via VACUUM
        dst_conn = init_sqlite_database(db_target)
        try:
            dst_conn.execute("BEGIN")
            dst_law_repo = SqliteLawRepository(dst_conn, ledger=None)
            dst_rel_repo = SqliteRelationRepository(dst_conn)
            dst_ledger = SqliteAuditLedger(dst_conn)

            article_version_count = 0
            for law in sorted(published_laws, key=lambda l: l.id.value):
                dst_law_repo.save(law)
                article_version_count += len(law.all_article_versions())

            for rel in exported_relations:
                dst_rel_repo.add_relation(rel)

            for ev in all_events:
                dst_ledger.append_event(ev)

            dst_conn.execute("COMMIT")
            dst_conn.execute("PRAGMA journal_mode = DELETE")
            dst_conn.execute("VACUUM")
        except Exception:
            if dst_conn.in_transaction:
                dst_conn.execute("ROLLBACK")
            raise
        finally:
            dst_conn.close()

        # 3. Build aligned `embeddings.npz` matrix
        vectors = NumpyVectorSearchAdapter(dimension=self._dimension)
        for law in sorted(published_laws, key=lambda l: l.id.value):
            vectors.index_law(law, self._embedder)
        vectors.save_npz(npz_target)

        # 4. Compute streaming SHA-256 digests, write canonical `ReleaseManifest` and sign it if a key was given
        db_sha, db_size = stream_file_sha256(db_target)
        npz_sha, npz_size = stream_file_sha256(npz_target)

        ts = (generated_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()

        manifest = ReleaseManifest(
            release_id=release_id.strip(),
            schema_version=SNAPSHOT_SCHEMA_VERSION,
            generated_at=ts,
            signer_key_id=signer_key_id,
            law_count=len(published_laws),
            article_version_count=article_version_count,
            embedding_dimension=vectors.dimension,
            ledger_tip_seq=tip_seq,
            ledger_tip_hash=tip_hash,
            artifacts=(
                SnapshotArtifactEntry(
                    filename=LAWS_DB_FILENAME,
                    sha256=db_sha,
                    size_bytes=db_size,
                ),
                SnapshotArtifactEntry(
                    filename=EMBEDDINGS_FILENAME,
                    sha256=npz_sha,
                    size_bytes=npz_size,
                ),
            ),
        )

        manifest_bytes = manifest.canonical_bytes()
        manifest_digest = manifest.manifest_sha256()

        manifest_target.write_bytes(manifest_bytes)
        signature_b64 = None
        if private_key_pem is not None:
            signature_b64 = sign_manifest_bytes(
                manifest_bytes, private_key_pem, private_key_password
            )
            sig_target.write_text(signature_b64 + "\n", encoding="ascii")

        if record_release_in_source:
            self._record_release_metadata(manifest, manifest_digest, signature_b64)

        return BuiltSnapshotBundle(
            output_dir=out_path,
            manifest=manifest,
            manifest_sha256=manifest_digest,
            signature_ed25519=signature_b64,
        )

    def _record_release_metadata(
        self,
        manifest: ReleaseManifest,
        manifest_sha256: str,
        signature_b64: str,
    ) -> None:
        with self._source_uow_factory() as uow:
            conn = getattr(uow, "connection", None) or getattr(uow, "_conn", None)
            if isinstance(conn, sqlite3.Connection):
                conn.execute(
                    """
                    INSERT INTO snapshot_releases (
                        release_id, schema_version, ledger_tip_seq, ledger_tip_hash,
                        manifest_sha256, signature_ed25519, signer_key_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        manifest.release_id,
                        manifest.schema_version,
                        manifest.ledger_tip_seq,
                        manifest.ledger_tip_hash,
                        manifest_sha256,
                        signature_b64,
                        manifest.signer_key_id,
                        manifest.generated_at,
                    ),
                )
            elif conn is not None:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO snapshot_releases (
                            release_id, schema_version, ledger_tip_seq, ledger_tip_hash,
                            manifest_sha256, signature_ed25519, signer_key_id, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            manifest.release_id,
                            manifest.schema_version,
                            manifest.ledger_tip_seq,
                            manifest.ledger_tip_hash,
                            manifest_sha256,
                            signature_b64,
                            manifest.signer_key_id,
                            manifest.generated_at,
                        ),
                    )
            uow.commit()
