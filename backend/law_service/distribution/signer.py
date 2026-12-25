"""Ed25519 key generation, detached signing, and constant-time verification for snapshot releases."""
from __future__ import annotations

import base64
from typing import Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from law_service.distribution.manifest import SnapshotIntegrityError
from law_service.domain import sha256_hex


def generate_ed25519_keypair(password: Optional[bytes] = None) -> tuple[bytes, bytes]:
    """Generate a fresh `(private_key_pem, public_key_pem)` Ed25519 keypair.

    With `password`, the private key PEM is encrypted and unusable without it.
    """
    encryption = (
        serialization.NoEncryption()
        if password is None
        else serialization.BestAvailableEncryption(password)
    )
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=encryption,
    )
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return (priv_pem, pub_pem)


def is_encrypted_private_key(pem_data: bytes) -> bool:
    return b"ENCRYPTED" in pem_data


def load_ed25519_private_key(
    pem_data: bytes | str, password: Optional[bytes] = None
) -> Ed25519PrivateKey:
    raw = pem_data.encode("utf-8") if isinstance(pem_data, str) else pem_data
    try:
        key = serialization.load_pem_private_key(raw, password=password)
    except Exception as exc:
        raise SnapshotIntegrityError(f"Failed to parse Ed25519 private key PEM: {exc}") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise SnapshotIntegrityError("Provided private key is not an Ed25519 key")
    return key


def load_ed25519_public_key(pem_data: bytes | str) -> Ed25519PublicKey:
    raw = pem_data.encode("utf-8") if isinstance(pem_data, str) else pem_data
    try:
        key = serialization.load_pem_public_key(raw)
    except Exception as exc:
        raise SnapshotIntegrityError(f"Failed to parse Ed25519 public key PEM: {exc}") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise SnapshotIntegrityError("Provided public key is not an Ed25519 key")
    return key


def derive_public_key_pem(
    private_key_pem: bytes | str, password: Optional[bytes] = None
) -> bytes:
    priv = load_ed25519_private_key(private_key_pem, password)
    return priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def compute_signer_key_id(public_key_pem: bytes | str) -> str:
    """Compute deterministic fingerprint `ed25519-<16hex>` from raw 32-byte Ed25519 public key."""
    pub = load_ed25519_public_key(public_key_pem)
    raw_32 = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return f"ed25519-{sha256_hex(raw_32)[:16]}"


def sign_manifest_bytes(
    manifest_bytes: bytes,
    private_key_pem: bytes | str,
    password: Optional[bytes] = None,
) -> str:
    """Sign canonical manifest bytes with Ed25519 and return standard Base64 signature string."""
    priv = load_ed25519_private_key(private_key_pem, password)
    sig_raw = priv.sign(manifest_bytes)
    return base64.b64encode(sig_raw).decode("ascii")


def verify_manifest_signature(
    manifest_bytes: bytes,
    signature_b64: str,
    public_key_pem: bytes | str,
) -> None:
    """Verify detached Ed25519 Base64 signature over `manifest_bytes` (raises `SnapshotIntegrityError`)."""
    pub = load_ed25519_public_key(public_key_pem)
    cleaned_sig = (signature_b64 or "").strip()
    if not cleaned_sig:
        raise SnapshotIntegrityError("Empty Ed25519 signature in release_manifest.json.sig")
    try:
        sig_bytes = base64.b64decode(cleaned_sig, validate=True)
    except Exception as exc:
        raise SnapshotIntegrityError(f"Malformed Base64 Ed25519 signature: {exc}") from exc

    try:
        pub.verify(sig_bytes, manifest_bytes)
    except InvalidSignature as exc:
        raise SnapshotIntegrityError(
            "Ed25519 signature verification failed: manifest or public key mismatch"
        ) from exc
