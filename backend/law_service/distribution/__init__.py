"""Signed air-gapped snapshot distribution bounded context (Ed25519 + SHA-256 + offline adapter)."""
from __future__ import annotations

from law_service.distribution.builder import BuiltSnapshotBundle, SnapshotBuilder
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
    generate_ed25519_keypair,
    is_encrypted_private_key,
    sign_manifest_bytes,
    verify_manifest_signature,
)
from law_service.distribution.snapshot_adapter import SnapshotNationalLawAdapter
from law_service.distribution.verifier import (
    sign_snapshot_bundle,
    verify_snapshot_bundle,
    verify_unsigned_snapshot_bundle,
)

__all__ = [
    "BuiltSnapshotBundle",
    "EMBEDDINGS_FILENAME",
    "LAWS_DB_FILENAME",
    "MANIFEST_FILENAME",
    "ReleaseManifest",
    "SIGNATURE_FILENAME",
    "SNAPSHOT_SCHEMA_VERSION",
    "SnapshotArtifactEntry",
    "SnapshotBuilder",
    "SnapshotIntegrityError",
    "SnapshotNationalLawAdapter",
    "compute_signer_key_id",
    "derive_public_key_pem",
    "generate_ed25519_keypair",
    "is_encrypted_private_key",
    "sign_manifest_bytes",
    "sign_snapshot_bundle",
    "stream_file_sha256",
    "verify_manifest_signature",
    "verify_snapshot_bundle",
    "verify_unsigned_snapshot_bundle",
]
