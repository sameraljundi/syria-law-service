"""Deterministic release manifest schema and streaming SHA-256 helpers for air-gapped bundles."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from law_service.domain import (
    GENESIS_HASH,
    LawDomainError,
    canonical_json_bytes,
    sha256_hex,
)
from law_service.domain.hashing import validate_sha256_hex

SNAPSHOT_SCHEMA_VERSION = "1.0"
MANIFEST_FILENAME = "release_manifest.json"
SIGNATURE_FILENAME = "release_manifest.json.sig"
LAWS_DB_FILENAME = "laws.sqlite"
EMBEDDINGS_FILENAME = "embeddings.npz"


class SnapshotIntegrityError(LawDomainError):
    """Raised when an offline snapshot fails Ed25519 signature, SHA-256 digest, or ledger verification."""


def stream_file_sha256(path: Path, *, chunk_size: int = 65536) -> tuple[str, int]:
    """Compute `(sha256_hex, size_bytes)` of `path` using bounded streaming reads."""
    hasher = hashlib.sha256()
    total_bytes = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
            total_bytes += len(chunk)
    return (hasher.hexdigest(), total_bytes)


@dataclass(frozen=True)
class SnapshotArtifactEntry:
    """Single file digest entry inside `ReleaseManifest`."""

    filename: str
    sha256: str
    size_bytes: int

    def __post_init__(self) -> None:
        name = (self.filename or "").strip()
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise SnapshotIntegrityError(f"Invalid snapshot artifact filename: {self.filename!r}")
        try:
            validate_sha256_hex(self.sha256, field_name=f"artifact[{name}].sha256")
        except Exception as exc:
            raise SnapshotIntegrityError(str(exc)) from exc
        if not isinstance(self.size_bytes, int) or self.size_bytes < 0:
            raise SnapshotIntegrityError(
                f"Invalid size_bytes for artifact {name}: {self.size_bytes!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


@dataclass(frozen=True)
class ReleaseManifest:
    """Cryptographically signed metadata manifest describing an air-gapped National Law release."""

    release_id: str
    schema_version: str
    generated_at: str
    signer_key_id: str
    law_count: int
    article_version_count: int
    embedding_dimension: int
    ledger_tip_seq: int
    ledger_tip_hash: str
    artifacts: tuple[SnapshotArtifactEntry, ...]

    def __post_init__(self) -> None:
        if not self.release_id or not self.release_id.strip():
            raise SnapshotIntegrityError("ReleaseManifest.release_id cannot be empty")
        if self.schema_version != SNAPSHOT_SCHEMA_VERSION:
            raise SnapshotIntegrityError(
                f"Unsupported snapshot schema_version {self.schema_version!r}; "
                f"expected {SNAPSHOT_SCHEMA_VERSION!r}"
            )
        if not self.signer_key_id or not self.signer_key_id.strip():
            raise SnapshotIntegrityError("ReleaseManifest.signer_key_id cannot be empty")
        if self.ledger_tip_seq < 0:
            raise SnapshotIntegrityError("ReleaseManifest.ledger_tip_seq must be >= 0")
        try:
            validate_sha256_hex(self.ledger_tip_hash, field_name="ledger_tip_hash")
        except Exception as exc:
            raise SnapshotIntegrityError(str(exc)) from exc
        if self.ledger_tip_seq == 0 and self.ledger_tip_hash != GENESIS_HASH:
            raise SnapshotIntegrityError(
                "Empty ledger (seq=0) must carry GENESIS_HASH as ledger_tip_hash"
            )
        ordered = tuple(sorted(self.artifacts, key=lambda a: a.filename))
        object.__setattr__(self, "artifacts", ordered)

    def to_dict(self) -> dict[str, Any]:
        return {
            "release_id": self.release_id,
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "signer_key_id": self.signer_key_id,
            "law_count": self.law_count,
            "article_version_count": self.article_version_count,
            "embedding_dimension": self.embedding_dimension,
            "ledger_tip_seq": self.ledger_tip_seq,
            "ledger_tip_hash": self.ledger_tip_hash,
            "artifacts": [a.to_dict() for a in self.artifacts],
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_dict())

    def manifest_sha256(self) -> str:
        return sha256_hex(self.canonical_bytes())

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ReleaseManifest":
        try:
            raw_artifacts = data["artifacts"]
            if not isinstance(raw_artifacts, list):
                raise SnapshotIntegrityError("Manifest 'artifacts' must be a list")
            artifacts = tuple(
                SnapshotArtifactEntry(
                    filename=str(item["filename"]),
                    sha256=str(item["sha256"]),
                    size_bytes=int(item["size_bytes"]),
                )
                for item in raw_artifacts
            )
            return cls(
                release_id=str(data["release_id"]),
                schema_version=str(data["schema_version"]),
                generated_at=str(data["generated_at"]),
                signer_key_id=str(data["signer_key_id"]),
                law_count=int(data["law_count"]),
                article_version_count=int(data["article_version_count"]),
                embedding_dimension=int(data["embedding_dimension"]),
                ledger_tip_seq=int(data["ledger_tip_seq"]),
                ledger_tip_hash=str(data["ledger_tip_hash"]),
                artifacts=artifacts,
            )
        except SnapshotIntegrityError:
            raise
        except Exception as exc:
            raise SnapshotIntegrityError(f"Malformed ReleaseManifest structure: {exc}") from exc

    @classmethod
    def from_json_bytes(cls, raw_bytes: bytes) -> "ReleaseManifest":
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise SnapshotIntegrityError(f"Invalid UTF-8 JSON in release_manifest.json: {exc}") from exc
        if not isinstance(parsed, Mapping):
            raise SnapshotIntegrityError("release_manifest.json root must be a JSON object")
        return cls.from_dict(parsed)
