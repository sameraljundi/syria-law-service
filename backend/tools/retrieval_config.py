"""Load retrieval_profiles.yaml and resolve profile for a query context."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _REPO_ROOT / "config" / "retrieval_profiles.yaml"


@dataclass
class RetrievalProfile:
    name: str
    query_class: str = "default"
    qdrant_filters: Dict[str, Any] = field(default_factory=dict)
    boost_fields: List[str] = field(default_factory=list)
    payload_boost_fields: List[str] = field(default_factory=list)
    require_graph: bool = False
    skip_dense: bool = False
    dense_weight: float = 0.5
    sparse_weight: float = 0.5
    demote_doc_patterns: List[str] = field(default_factory=list)
    prefer_doc_patterns: List[str] = field(default_factory=list)


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        import yaml
    except ImportError:
        return _fallback_config(path)
    if not path.is_file():
        return _fallback_config(path)
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def _fallback_config(path: Path) -> Dict[str, Any]:
    if path.name == "retrieval_profiles.yaml":
        return {
            "default_profile": "default",
            "legal_filter_domains": ["tax", "commercial", "labor", "general"],
            "profiles": {
                "default": {
                    "query_class": "default",
                    "dense_weight": 0.5,
                    "sparse_weight": 0.5,
                    "qdrant_filters": {"status": ["in_force", "amended", "active"]},
                },
                "tax_query": {
                    "query_class": "tax_query",
                    "match": {"domains": ["tax"]},
                    "dense_weight": 0.4,
                    "sparse_weight": 0.6,
                    "qdrant_filters": {"domain": "tax", "status": ["in_force", "amended"]},
                },
            },
        }
    return {}


@lru_cache(maxsize=1)
def load_retrieval_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    path = Path(config_path) if config_path else _DEFAULT_PATH
    return _load_yaml(path)


def clear_retrieval_config_cache() -> None:
    load_retrieval_config.cache_clear()


def legal_filter_domains(config: Optional[Dict[str, Any]] = None) -> List[str]:
    cfg = config or load_retrieval_config()
    return list(cfg.get("legal_filter_domains") or [])


def _profile_from_dict(name: str, raw: Dict[str, Any]) -> RetrievalProfile:
    dw = float(raw.get("dense_weight", 0.5))
    sw = float(raw.get("sparse_weight", 0.5))
    total = dw + sw
    if total <= 0:
        dw, sw = 0.5, 0.5
    else:
        dw, sw = dw / total, sw / total
    return RetrievalProfile(
        name=name,
        query_class=str(raw.get("query_class") or name),
        qdrant_filters=dict(raw.get("qdrant_filters") or {}),
        boost_fields=list(raw.get("boost_fields") or []),
        payload_boost_fields=list(raw.get("payload_boost_fields") or []),
        require_graph=bool(raw.get("require_graph")),
        skip_dense=bool(raw.get("skip_dense")),
        dense_weight=dw,
        sparse_weight=sw,
        demote_doc_patterns=list(raw.get("demote_doc_patterns") or []),
        prefer_doc_patterns=list(raw.get("prefer_doc_patterns") or []),
    )


def _clause_hits(
    match: Dict[str, Any],
    *,
    intent: Optional[str],
    domain: Optional[str],
    query: str,
    collections: Optional[List[str]],
) -> List[bool]:
    """Evaluate each present match clause; empty list means no constraints (never auto-match)."""
    hits: List[bool] = []
    if match.get("intents"):
        if intent:
            hits.append(intent.upper() in [str(i).upper() for i in match["intents"]])
        else:
            hits.append(False)
    if match.get("domains"):
        if domain:
            hits.append(domain.lower() in [str(d).lower() for d in match["domains"]])
        else:
            hits.append(False)
    if match.get("collections"):
        if collections:
            wanted = set(match["collections"])
            hits.append(bool(wanted.intersection(collections)))
        else:
            hits.append(False)
    patterns = match.get("query_patterns") or []
    if patterns:
        q_lower = (query or "").lower()
        hits.append(any(p.lower() in q_lower for p in patterns))
    regexes = match.get("query_regex") or []
    if regexes:
        q = query or ""
        ok = False
        for rx in regexes:
            try:
                if re.search(rx, q):
                    ok = True
                    break
            except re.error:
                continue
        hits.append(ok)
    return hits


def _matches(
    raw: Dict[str, Any],
    *,
    intent: Optional[str],
    domain: Optional[str],
    query: str,
    collections: Optional[List[str]] = None,
) -> bool:
    match = raw.get("match") or {}
    if not match:
        return False
    hits = _clause_hits(
        match, intent=intent, domain=domain, query=query, collections=collections
    )
    if not hits:
        return False
    mode = str(raw.get("match_mode") or match.get("mode") or "all").lower()
    if mode == "any":
        return any(hits)
    return all(hits)


def resolve_profile(
    *,
    intent: Optional[str] = None,
    domain: Optional[str] = None,
    query: str = "",
    collections: Optional[List[str]] = None,
    config: Optional[Dict[str, Any]] = None,
) -> RetrievalProfile:
    cfg = config or load_retrieval_config()
    profiles = cfg.get("profiles") or {}
    default_name = cfg.get("default_profile", "default")
    best: Optional[RetrievalProfile] = None

    for name, raw in profiles.items():
        if name == default_name:
            continue
        if not isinstance(raw, dict):
            continue
        if _matches(raw, intent=intent, domain=domain, query=query, collections=collections):
            best = _profile_from_dict(name, raw)
            break

    if best:
        return best
    default_raw = profiles.get(default_name) or {}
    return _profile_from_dict(default_name, default_raw if isinstance(default_raw, dict) else {})


def apply_doc_pattern_scores(
    hits: List[Dict[str, Any]],
    *,
    demote: Optional[List[str]] = None,
    prefer: Optional[List[str]] = None,
    demote_delta: float = -0.15,
    prefer_delta: float = 0.12,
) -> List[Dict[str, Any]]:
    """Boost/demote hits whose document_id or title matches profile patterns."""
    if not hits or (not demote and not prefer):
        return hits
    demote = demote or []
    prefer = prefer or []
    adjusted: List[Dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        pl = hit.get("payload") or {}
        blob = " ".join(
            str(pl.get(k) or "")
            for k in ("document_id", "doc_id", "title_en", "title_ar", "law_id")
        ).upper()
        bonus = 0.0
        for pat in demote:
            if pat and pat.upper() in blob:
                bonus += demote_delta
        for pat in prefer:
            if pat and pat.upper() in blob:
                bonus += prefer_delta
        if bonus:
            hit = dict(hit)
            hit["score"] = float(hit.get("score", 0)) + bonus
            hit["_pattern_bonus"] = bonus
        adjusted.append(hit)
    adjusted.sort(key=lambda h: h.get("score", 0), reverse=True)
    return adjusted


def qdrant_filter_conditions(
    profile: RetrievalProfile,
    *,
    domain: Optional[str] = None,
    access_tiers: Optional[List[str]] = None,
    collection: str = "sovereign_legal_nodes",
) -> List[Dict[str, Any]]:
    """Build Qdrant filter must-clauses from profile + runtime context."""
    from tools.collection_router import COLLECTION_LEGAL

    must: List[Dict[str, Any]] = []
    if collection != COLLECTION_LEGAL:
        return must

    filters = profile.qdrant_filters or {}
    for key, val in filters.items():
        if key == "domain" and domain:
            must.append({"key": "domain", "match": {"value": domain}})
            continue
        if isinstance(val, list):
            must.append({"key": key, "match": {"any": val}})
        else:
            must.append({"key": key, "match": {"value": val}})

    if domain and "domain" not in filters:
        domains = legal_filter_domains()
        if domain in domains:
            must.append({"key": "domain", "match": {"value": domain}})

    if access_tiers:
        must.append({"key": "access_tier", "match": {"any": list(access_tiers)}})
    return must
