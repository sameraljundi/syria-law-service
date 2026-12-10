"""Fail-closed verifier for signed air-gapped National Law snapshot bundles."""
from __future__ import annotations

import hmac
from pathlib import Path
from typing import Optional

from law_service.distribution.manifest import (
    EMBEDDINGS_FILENAME,
    LAWS_DB_FILENAME,
    MANIFEST_FILENAME,
    SIGNATURE_FILENAME,
    ReleaseManifest,
    SnapshotIntegrityError,
    stream_file_sha256,
)
from law_service.distribution.signer import (
    compute_signer_key_id,
    verify_manifest_signature,
)
from law_service.domain import GENESIS_HASH, AuditChainTamperError, verify_event_chain
from law_service.infrastructure.persistence import SqliteUnitOfWork

_REQUIRED_ARTIFACTS = frozenset({LAWS_DB_FILENAME, EMBEDDINGS_FILENAME})


def _resolve_public_key_pem(
    *,
    public_key_pem: Optional[bytes | str] = None,
    public_key_path: Optional[str | Path] = None,
) -> bytes:
    if public_key_pem is not None:
        return (
            public_key_pem.encode("utf-8")
            if isinstance(public_key_pem, str)
            else public_key_pem
        )
    if public_key_path is not None:
        p = Path(public_key_path)
        if not p.is_file():
            raise SnapshotIntegrityError(f"Trusted public key file not found: {p}")
        return p.read_bytes()
    raise SnapshotIntegrityError(
        "Trusted Ed25519 public key is required to verify air-gapped snapshot bundle"
    )


def verify_snapshot_bundle(
    snapshot_dir: str | Path,
    *,
    public_key_pem: Optional[bytes | str] = None,
    public_key_path: Optional[str | Path] = None,
) -> ReleaseManifest:
    """Authenticate and verify an offline snapshot directory before opening any read handle.

    Verification sequence (fail-closed):
      1. Authenticate detached Ed25519 signature over raw `release_manifest.json` bytes.
      2. Parse `ReleaseManifest`, verify canonical byte serialization & `signer_key_id`.
      3. Stream-hash every artifact (`laws.sqlite`, `embeddings.npz`) and verify byte size + SHA-256.
      4. Open `laws.sqlite` read-only and verify WORM `law_lifecycle_events` chain + tip hash.
    """
    bundle_dir = Path(snapshot_dir)
    if not bundle_dir.is_dir():
        raise SnapshotIntegrityError(f"Snapshot directory does not exist: {bundle_dir}")

    manifest_path = bundle_dir / MANIFEST_FILENAME
    sig_path = bundle_dir / SIGNATURE_FILENAME
    if not manifest_path.is_file():
        raise SnapshotIntegrityError(f"Missing {MANIFEST_FILENAME} in {bundle_dir}")
    if not sig_path.is_file():
        raise SnapshotIntegrityError(f"Missing {SIGNATURE_FILENAME} in {bundle_dir}")

    pub_pem = _resolve_public_key_pem(
        public_key_pem=public_key_pem,
        public_key_path=public_key_path,
    )
    manifest_bytes = manifest_path.read_bytes()
    signature_b64 = sig_path.read_text(encoding="utf-8").strip()

    # Step 1: Verify Ed25519 signature BEFORE trusting manifest contents
    verify_manifest_signature(manifest_bytes, signature_b64, pub_pem)

    # Step 2: Parse manifest and verify signer key ID & canonical form
    manifest = ReleaseManifest.from_json_bytes(manifest_bytes)
    expected_key_id = compute_signer_key_id(pub_pem)
    if not hmac.compare_digest(manifest.signer_key_id, expected_key_id):
        raise SnapshotIntegrityError(
            f"Manifest signer_key_id ({manifest.signer_key_id}) does not match trusted public key ({expected_key_id})"
        )
    if manifest_bytes != manifest.canonical_bytes():
        raise SnapshotIntegrityError("release_manifest.json is not in canonical byte format")

    # Step 3: Verify required artifact set, byte lengths, and SHA-256 digests
    listed_names = {a.filename for a in manifest.artifacts}
    missing_required = _REQUIRED_ARTIFACTS - listed_names
    if missing_required:
        raise SnapshotIntegrityError(
            f"Manifest missing required snapshot artifacts: {sorted(missing_required)}"
        )

    for artifact in manifest.artifacts:
        file_path = bundle_dir / artifact.filename
        if not file_path.is_file():
            raise SnapshotIntegrityError(f"Missing snapshot artifact file on disk: {file_path}")
        actual_sha256, actual_size = stream_file_sha256(file_path)
        if actual_size != artifact.size_bytes:
            raise SnapshotIntegrityError(
                f"Artifact size mismatch for {artifact.filename}: "
                f"expected {artifact.size_bytes} bytes, got {actual_size} bytes"
            )
        if not hmac.compare_digest(actual_sha256, artifact.sha256):
            raise SnapshotIntegrityError(
                f"Artifact SHA-256 mismatch for {artifact.filename}: "
                f"expected {artifact.sha256}, got {actual_sha256}"
            )

    # Step 4: Verify SQLite read-only open and WORM hash-chain continuity up to manifest tip
    laws_db_path = bundle_dir / LAWS_DB_FILENAME
    try:
        with SqliteUnitOfWork(laws_db_path, read_only=True) as ro_uow:
            tip_seq, tip_hash = ro_uow.ledger.get_tip()
            if tip_seq != manifest.ledger_tip_seq or not hmac.compare_digest(
                tip_hash, manifest.ledger_tip_hash
            ):
                raise SnapshotIntegrityError(
                    f"SQLite WORM ledger tip ({tip_seq}, {tip_hash}) does not match "
                    f"signed manifest ({manifest.ledger_tip_seq}, {manifest.ledger_tip_hash})"
                )
            if tip_seq > 0:
                events = ro_uow.ledger.list_events_since(0, limit=tip_seq + 1)
                if len(events) != tip_seq:
                    raise SnapshotIntegrityError(
                        f"Expected {tip_seq} contiguous WORM events in snapshot, found {len(events)}"
                    )
                verify_event_chain(
                    events,
                    expected_start_seq=1,
                    expected_start_prev_hash=GENESIS_HASH,
                )
    except SnapshotIntegrityError:
        raise
    except AuditChainTamperError as exc:
        raise SnapshotIntegrityError(f"Snapshot WORM ledger tampered: {exc}") from exc
    except Exception as exc:
        raise SnapshotIntegrityError(f"Failed to verify SQLite database in snapshot: {exc}") from exc

    return manifest
