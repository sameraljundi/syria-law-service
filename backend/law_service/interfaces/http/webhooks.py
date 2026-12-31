"""Standard Webhooks (HMAC-SHA256 v1) signing and replay-safe verification."""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence


def _decode_whsec(secret: str) -> bytes:
    raw = secret.strip()
    if raw.startswith("whsec_"):
        raw = raw[len("whsec_") :]
    return base64.b64decode(raw)


def sign_webhook_payload(
    *,
    payload_bytes: bytes,
    secret: str,
    webhook_id: Optional[str] = None,
    timestamp: Optional[int] = None,
) -> dict[str, str]:
    """Produce Standard Webhooks headers (`webhook-id`, `webhook-timestamp`, `webhook-signature`)."""
    msg_id = webhook_id or f"msg_{uuid.uuid4().hex}"
    ts = int(time.time()) if timestamp is None else int(timestamp)
    signed_content = f"{msg_id}.{ts}.".encode("utf-8") + payload_bytes
    digest = hmac.new(_decode_whsec(secret), signed_content, hashlib.sha256).digest()
    sig_b64 = base64.b64encode(digest).decode("ascii")
    return {
        "webhook-id": msg_id,
        "webhook-timestamp": str(ts),
        "webhook-signature": f"v1,{sig_b64}",
    }


def verify_webhook_signature(
    *,
    payload_bytes: bytes,
    headers: Mapping[str, str],
    secrets: Sequence[str],
    now: Optional[int] = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify a Standard Webhooks signature with constant-time comparison and replay window.

    Supports space-delimited dual signatures for zero-downtime secret rotation.
    """
    lower = {k.lower(): v for k, v in headers.items()}
    msg_id = lower.get("webhook-id", "").strip()
    ts_raw = lower.get("webhook-timestamp", "").strip()
    sig_header = lower.get("webhook-signature", "").strip()
    if not msg_id or not ts_raw or not sig_header:
        return False

    try:
        ts = int(ts_raw)
    except ValueError:
        return False

    current = int(time.time()) if now is None else int(now)
    if abs(current - ts) > tolerance_seconds:
        return False

    signed_content = f"{msg_id}.{ts}.".encode("utf-8") + payload_bytes
    expected_sigs: list[str] = []
    for sec in secrets:
        digest = hmac.new(_decode_whsec(sec), signed_content, hashlib.sha256).digest()
        expected_sigs.append(f"v1,{base64.b64encode(digest).decode('ascii')}")

    for candidate in sig_header.split():
        for expected in expected_sigs:
            if hmac.compare_digest(candidate, expected):
                return True
    return False
