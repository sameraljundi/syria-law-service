"""Load tenant access policy from config/tenant_access.yaml."""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "tenant_access.yaml"


@lru_cache(maxsize=1)
def _load_config() -> Dict[str, Any]:
    if not _CONFIG_PATH.is_file():
        return {}
    try:
        import yaml
        return yaml.safe_load(_CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except ImportError:
        logger.warning("PyYAML not installed; tenant_access.yaml ignored")
        return {}
    except Exception as e:
        logger.warning("tenant_access config load failed: %s", e)
        return {}


def tenant_policy(tenant_id: str) -> Optional[Dict[str, Any]]:
    tenants = _load_config().get("tenants") or {}
    row = tenants.get(tenant_id)
    if isinstance(row, dict):
        return row
    return tenants.get("default") if isinstance(tenants.get("default"), dict) else None


def access_tiers_for_tenant(tenant_id: str) -> Optional[List[str]]:
    policy = tenant_policy(tenant_id)
    if not policy:
        return None
    tiers = policy.get("access_tiers")
    return [str(t) for t in tiers] if tiers else None


def allowed_domains_for_tenant(tenant_id: str) -> Optional[List[str]]:
    policy = tenant_policy(tenant_id)
    if not policy:
        return None
    domains = policy.get("allowed_domains") or []
    return [str(d) for d in domains] if domains else None


def retrieval_profile_boost_for_tenant(tenant_id: str) -> Optional[str]:
    policy = tenant_policy(tenant_id)
    if not policy:
        return None
    boost = policy.get("retrieval_profile_boost")
    return str(boost) if boost else None


def risk_tags_for_tenant(tenant_id: str) -> List[str]:
    policy = tenant_policy(tenant_id)
    if not policy:
        return []
    return [str(t) for t in (policy.get("risk_tags") or [])]


def apply_tenant_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Enrich request metadata with tenant profile fields for retrieval/audit."""
    meta = dict(metadata or {})
    tenant = meta.get("tenant_id")
    if not tenant:
        return meta
    tiers = access_tiers_for_tenant(str(tenant))
    if tiers and not meta.get("access_tiers"):
        meta["access_tiers"] = tiers
    domains = allowed_domains_for_tenant(str(tenant))
    if domains and not meta.get("allowed_domains"):
        meta["allowed_domains"] = domains
    boost = retrieval_profile_boost_for_tenant(str(tenant))
    if boost and not meta.get("retrieval_profile_boost"):
        meta["retrieval_profile_boost"] = boost
    tags = risk_tags_for_tenant(str(tenant))
    if tags:
        meta["risk_tags"] = tags
    return meta
