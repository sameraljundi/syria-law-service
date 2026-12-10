"""Tiered consumer authentication & RBAC resolver backed by `config/law_service_consumers.yaml`."""
from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from law_service.domain import ClearanceLevel, ConsumerPrincipal, ConsumerTier

_DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[4] / "config" / "law_service_consumers.yaml"
)


def resolve_consumers_config_path(config_path: Optional[Path | str] = None) -> Path:
    """Resolve consumer RBAC YAML path from explicit argument, env var, or repo default."""
    if config_path is not None:
        return Path(config_path)
    env_path = (os.getenv("LAW_SERVICE_CONSUMERS_CONFIG") or "").strip()
    if env_path:
        return Path(env_path)
    return _DEFAULT_CONFIG_PATH

_CLEARANCE_NAME_MAP: dict[str, ClearanceLevel] = {
    "public": ClearanceLevel.PUBLIC,
    "semi_gov_restricted": ClearanceLevel.SEMI_GOV_RESTRICTED,
    "gov_internal": ClearanceLevel.GOV_INTERNAL,
    "sovereign_authority": ClearanceLevel.SOVEREIGN_AUTHORITY,
}


def _parse_clearance(raw: Any) -> ClearanceLevel:
    if isinstance(raw, int):
        return ClearanceLevel(raw)
    key = str(raw or "public").strip().lower()
    if key in _CLEARANCE_NAME_MAP:
        return _CLEARANCE_NAME_MAP[key]
    return ClearanceLevel(int(key))


def _sha256_hex(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RegisteredConsumer:
    """Registered consumer definition bound to an API key digest."""

    principal: ConsumerPrincipal
    key_sha256: Optional[str] = None


class AuthError(Exception):
    """Raised when an HTTP request fails authentication (401)."""


class ConsumerAuthRegistry:
    """Authenticates `X-API-Key` / `Authorization: Bearer <token>` into `ConsumerPrincipal`."""

    def __init__(
        self,
        *,
        consumers_by_hash: Mapping[str, ConsumerPrincipal],
        require_auth_for_reads: bool = False,
        default_anonymous_rate_limit: int = 60,
    ) -> None:
        self._by_hash = dict(consumers_by_hash)
        self._require_auth_for_reads = require_auth_for_reads
        self._anonymous_principal = ConsumerPrincipal(
            consumer_id="anonymous-public",
            tier=ConsumerTier.PRIVATE,
            clearance=ClearanceLevel.PUBLIC,
            rate_limit_per_minute=default_anonymous_rate_limit,
        )

    @property
    def require_auth_for_reads(self) -> bool:
        return self._require_auth_for_reads

    @classmethod
    def from_yaml(
        cls,
        config_path: Optional[Path | str] = None,
        *,
        explicit_api_keys: Optional[Mapping[str, ConsumerPrincipal]] = None,
        require_auth_for_reads: Optional[bool] = None,
    ) -> "ConsumerAuthRegistry":
        path = resolve_consumers_config_path(config_path)
        raw_cfg: dict[str, Any] = {}
        if path.is_file():
            raw_cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

        auth_cfg = raw_cfg.get("auth") or {}
        req_reads = (
            require_auth_for_reads
            if require_auth_for_reads is not None
            else bool(auth_cfg.get("require_auth_for_reads", False))
        )
        anon_rpm = int(auth_cfg.get("default_anonymous_rate_limit_per_minute", 60))

        by_hash: dict[str, ConsumerPrincipal] = {}
        for consumer_id, entry in (raw_cfg.get("consumers") or {}).items():
            if not isinstance(entry, Mapping):
                continue
            principal = ConsumerPrincipal(
                consumer_id=str(consumer_id),
                tier=ConsumerTier(str(entry["tier"]).strip().lower()),
                entity_id=entry.get("entity_id"),
                clearance=_parse_clearance(entry.get("clearance")),
                allowed_domains=frozenset(entry.get("allowed_domains") or ()),
                can_view_drafts=bool(entry.get("can_view_drafts", False)),
                rate_limit_per_minute=int(entry.get("rate_limit_per_minute", 120)),
            )

            key_hash = (entry.get("api_key_sha256") or "").strip().lower()
            if not key_hash:
                env_name = entry.get("api_key_env")
                raw_secret = os.getenv(str(env_name)) if env_name else entry.get("api_key")
                if raw_secret:
                    key_hash = _sha256_hex(str(raw_secret).strip())
            if key_hash:
                by_hash[key_hash] = principal

        if explicit_api_keys:
            for secret, principal in explicit_api_keys.items():
                if secret and secret.strip():
                    by_hash[_sha256_hex(secret.strip())] = principal

        return cls(
            consumers_by_hash=by_hash,
            require_auth_for_reads=req_reads,
            default_anonymous_rate_limit=anon_rpm,
        )

    @staticmethod
    def extract_token(
        x_api_key: Optional[str],
        authorization: Optional[str],
    ) -> Optional[str]:
        if x_api_key and x_api_key.strip():
            return x_api_key.strip()
        if authorization and authorization.strip():
            parts = authorization.strip().split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
                return parts[1].strip()
        return None

    def resolve_principal(
        self,
        *,
        x_api_key: Optional[str] = None,
        authorization: Optional[str] = None,
        require_authenticated: bool = False,
    ) -> ConsumerPrincipal:
        token = self.extract_token(x_api_key, authorization)
        if token is None:
            if require_authenticated or self._require_auth_for_reads:
                raise AuthError("Missing API credentials (provide X-API-Key or Bearer token)")
            return self._anonymous_principal

        candidate_hash = _sha256_hex(token)
        for stored_hash, principal in self._by_hash.items():
            if hmac.compare_digest(candidate_hash, stored_hash):
                return principal

        raise AuthError("Invalid or revoked API key")
