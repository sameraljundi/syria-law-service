"""Deterministic canonical JSON serialization and SHA-256 hash-chain primitives."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from enum import Enum
from typing import Any, Mapping

from law_service.domain.errors import InvalidValueObjectError

GENESIS_HASH: str = "0" * 64
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def is_valid_sha256_hex(value: str) -> bool:
    return isinstance(value, str) and bool(_HEX64_RE.match(value))


def validate_sha256_hex(value: str, field_name: str = "hash") -> str:
    if not is_valid_sha256_hex(value):
        raise InvalidValueObjectError(
            f"{field_name} must be a 64-character lowercase hexadecimal SHA-256 digest; got {value!r}"
        )
    return value


def _normalize_for_canonical_json(obj: Any) -> Any:
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Enum):
        return _normalize_for_canonical_json(obj.value)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, Mapping):
        return {
            str(k): _normalize_for_canonical_json(v)
            for k, v in sorted(obj.items(), key=lambda item: str(item[0]))
        }
    if isinstance(obj, (set, frozenset)):
        normalized = [_normalize_for_canonical_json(item) for item in obj]
        return sorted(normalized, key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    if isinstance(obj, (list, tuple)):
        return [_normalize_for_canonical_json(item) for item in obj]
    raise TypeError(f"Unsupported type for canonical JSON hashing: {type(obj).__name__}")


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize arbitrary domain payloads into deterministic UTF-8 canonical JSON bytes."""
    normalized = _normalize_for_canonical_json(obj)
    rendered = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return rendered.encode("utf-8")


def sha256_hex(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def compute_content_hash(payload: Mapping[str, Any]) -> str:
    return sha256_hex(canonical_json_bytes(payload))


def compute_chained_event_hash(event_payload: Mapping[str, Any], prev_hash: str) -> str:
    """Compute SHA-256(canonical_json({'payload': event_payload, 'prev_hash': prev_hash}))."""
    validate_sha256_hex(prev_hash, field_name="prev_hash")
    envelope = {
        "payload": event_payload,
        "prev_hash": prev_hash,
    }
    return sha256_hex(canonical_json_bytes(envelope))
