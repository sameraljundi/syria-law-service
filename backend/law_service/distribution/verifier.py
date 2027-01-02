"""Fail-closed verifier for signed air-gapped National Law snapshot bundles."""
from __future__ import annotations

import hmac
import os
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
    derive_public_key_pem,
    sign_manifest_bytes,
    verify_manifest_signature,
)
from law_service.domain import (
    GENESIS_HASH,
    AuditChainTamperError,
    verify_event_chain,
    verify_law_content_against_events,
)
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

    return _verify_bundle_contents(bundle_dir, manifest_bytes, pub_pem)


def verify_unsigned_snapshot_bundle(
    snapshot_dir: str | Path,
    *,
    public_key_pem: bytes | str,
) -> tuple[ReleaseManifest, bytes]:
    """Check a finished but unsigned bundle, and return its manifest and the exact bytes to sign.

    Runs every check of `verify_snapshot_bundle` except the signature, and refuses a bundle that
    already has one or that was built for another key.
    """
    bundle_dir = Path(snapshot_dir)
    manifest_path = bundle_dir / MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise SnapshotIntegrityError(f"Missing {MANIFEST_FILENAME} in {bundle_dir}")
    if (bundle_dir / SIGNATURE_FILENAME).exists():
        raise SnapshotIntegrityError(f"Snapshot is already signed: {bundle_dir}")
    manifest_bytes = manifest_path.read_bytes()
    return _verify_bundle_contents(bundle_dir, manifest_bytes, public_key_pem), manifest_bytes


def sign_snapshot_bundle(
    snapshot_dir: str | Path,
    *,
    private_key_pem: bytes | str,
    private_key_password: Optional[bytes] = None,
    expected_manifest_bytes: Optional[bytes] = None,
) -> ReleaseManifest:
    """Check a finished unsigned bundle, then sign it. Nothing is written if any check fails.

    `expected_manifest_bytes` is the manifest the signer was shown; a bundle changed since is refused.
    """
    pub_pem = derive_public_key_pem(private_key_pem, private_key_password)
    manifest, manifest_bytes = verify_unsigned_snapshot_bundle(
        snapshot_dir, public_key_pem=pub_pem
    )
    if expected_manifest_bytes is not None and manifest_bytes != expected_manifest_bytes:
        raise SnapshotIntegrityError("Release changed after it was shown")
    signature_b64 = sign_manifest_bytes(manifest_bytes, private_key_pem, private_key_password)

    sig_path = Path(snapshot_dir) / SIGNATURE_FILENAME
    tmp_path = sig_path.with_name(sig_path.name + ".tmp")
    tmp_path.write_text(signature_b64 + "\n", encoding="ascii")
    os.replace(tmp_path, sig_path)
    return manifest


def _verify_bundle_contents(
    bundle_dir: Path, manifest_bytes: bytes, pub_pem: bytes | str
) -> ReleaseManifest:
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
                events_by_law: dict[str, list] = {}
                for ev in events:
                    events_by_law.setdefault(ev.law_id, []).append(ev)
                live_hashes = ro_uow.laws.read_verified_article_hashes()
                for law_id, art_hashes in live_hashes.items():
                    law_evs = events_by_law.get(law_id)
                    if law_evs:
                        verify_law_content_against_events(law_id, art_hashes, law_evs)
    except SnapshotIntegrityError:
        raise
    except AuditChainTamperError as exc:
        raise SnapshotIntegrityError(f"Snapshot WORM ledger tampered: {exc}") from exc
    except Exception as exc:
        raise SnapshotIntegrityError(f"Failed to verify SQLite database in snapshot: {exc}") from exc

    return manifest
