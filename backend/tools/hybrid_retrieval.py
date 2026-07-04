"""
hybrid_retrieval.py — dense (Qdrant) + sparse (PG FTS / alias) fusion with optional rerank.

Future extension point: replace sparse_search() with Elastic/BM25 without changing callers.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx

from tools.collection_router import COLLECTION_GUIDES, COLLECTION_LEGAL, route_query
from tools.hybrid_fusion import (
    HYBRID_FUSION,
    LEXICAL_SPARSE_MIN,
    RRF_K,
    SEMANTIC_DENSE_MIN,
    WEIGHTED_ALPHA,
    RetrievalProfile,
    apply_boost_fields,
    apply_payload_boosts,
    classify_retrieval_profile,
    fuse_ranklists,
    reciprocal_rank_fusion,
    weighted_fusion,
)
from tools.rerank import rerank_hits
from tools.embeddings import embed_text
from tools.qdrant_connect import qdrant_http_headers, qdrant_url as _qdrant_base_url
from tools.retrieval_config import (
    apply_doc_pattern_scores,
    qdrant_filter_conditions,
    resolve_profile,
)

try:
    from orchestrator.metrics import observe_retrieval
except ImportError:
    def observe_retrieval(**_kwargs):  # type: ignore[misc]
        return None

logger = logging.getLogger(__name__)

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
RAG_LIMIT = int(os.getenv("RAG_SEARCH_LIMIT", "20"))
RAG_RERANK_LIMIT = int(os.getenv("RAG_RERANK_LIMIT", "5"))
EMBED_TIMEOUT = float(os.getenv("RAG_EMBED_TIMEOUT", "90"))
QDRANT_TIMEOUT = float(os.getenv("RAG_QDRANT_TIMEOUT", "30"))

_LAW_REF_RE = re.compile(
    r"(?:law|decree|legislation|قانون|مرسوم)\s*[#№]?\s*(\d+)\s*(?:/|لعام|\s+of\s+|\s*[/\\]\s*)?\s*(\d{4})",
    re.I,
)

def _status_filter(collection: str, profile=None) -> List[Dict]:
    if collection != COLLECTION_LEGAL:
        return []
    if os.getenv("RAG_STATUS_FILTER", "1").lower() in ("0", "false", "no"):
        return []
    prof = profile or resolve_profile()
    status_vals = (prof.qdrant_filters or {}).get("status")
    if status_vals:
        return [{"key": "status", "match": {"any": list(status_vals)}}]
    return [{"key": "status", "match": {"any": ["in_force", "amended", "active"]}}]


def _legal_filter_domain(domain: str | None, collection: str) -> str | None:
    if not domain or collection != COLLECTION_LEGAL:
        return None
    from tools.retrieval_config import legal_filter_domains

    if domain in legal_filter_domains():
        return domain
    return None


@dataclass
class HybridResult:
    hits: List[Dict]
    dense_count: int
    sparse_count: int
    fused_count: int
    profile_name: str = "default"
    query_class: str = "default"


def detect_law_ref(query: str) -> bool:
    return bool(_LAW_REF_RE.search(query or ""))


def embed(text: str) -> List[float]:
    return embed_text(text)


def dense_search(
    query: str,
    *,
    domain: str | None,
    score_threshold: float,
    force_collections: list[str] | None,
    access_tiers: Optional[List[str]],
    limit: int,
    intent: Optional[str] = None,
) -> List[Dict]:
    vec = embed(query)
    collections = force_collections or route_query(query)
    profile = resolve_profile(intent=intent, domain=domain, query=query, collections=collections)
    per_collection_limit = max(RAG_LIMIT, limit * 4 // max(len(collections), 1))
    merged: List[Dict] = []
    for collection in collections:
        try:
            must = qdrant_filter_conditions(
                profile,
                domain=domain,
                access_tiers=access_tiers,
                collection=collection,
            )
            if not must:
                must = list(_status_filter(collection, profile))
            elif collection == COLLECTION_LEGAL and os.getenv("RAG_STATUS_FILTER", "1").lower() not in ("0", "false", "no"):
                status_clause = _status_filter(collection, profile)
                if status_clause and not any(c.get("key") == "status" for c in must):
                    must.extend(status_clause)
            legal_domain = _legal_filter_domain(domain, collection)
            if legal_domain and not any(c.get("key") == "domain" for c in must):
                must.append({"key": "domain", "match": {"value": legal_domain}})
            payload: dict = {
                "vector": vec,
                "limit": per_collection_limit,
                "with_payload": True,
                "score_threshold": score_threshold,
            }
            if must:
                payload["filter"] = {"must": must}
            with httpx.Client(timeout=QDRANT_TIMEOUT) as c:
                r = c.post(
                    f"{_qdrant_base_url()}/collections/{collection}/points/search",
                    json=payload,
                    headers=qdrant_http_headers(),
                )
                r.raise_for_status()
                hits = r.json().get("result", [])
                for hit in hits:
                    hit["collection"] = collection
                merged.extend(hits)
        except Exception as e:
            logger.warning("hybrid_retrieval: collection %s failed: %s", collection, e)
    merged.sort(key=lambda h: h.get("score", 0), reverse=True)
    return merged


def sparse_search(query: str, *, domain: str | None, limit: int = 5) -> List[Dict]:
    """Postgres FTS + manifest alias resolution (sparse leg)."""
    if os.getenv("RAG_HYBRID_FTS", "1").lower() in ("0", "false", "no"):
        return []
    try:
        from tools.alias_resolver import resolve_canonical_id
        from tools.pg_law_lookup import search_laws

        scope = [domain] if domain else None
        laws = search_laws(query=query, scope=scope, limit=limit)
        alias_cid = resolve_canonical_id(query)
        hits: List[Dict] = []
        seen: set[str] = set()

        if alias_cid and alias_cid not in seen:
            seen.add(alias_cid)
            hits.append({
                "score": 0.85,
                "payload": {
                    "document_id": alias_cid,
                    "title_en": "",
                    "title_ar": "",
                    "text_english": "",
                    "status": "in_force",
                    "source": "manifest_alias",
                },
                "collection": COLLECTION_LEGAL,
            })

        for law in laws:
            if not isinstance(law, dict) or law.get("error"):
                continue
            doc_id = law.get("canonical_id") or law.get("id") or law.get("law_id")
            if not doc_id or str(doc_id) in seen:
                continue
            seen.add(str(doc_id))
            hits.append({
                "score": 0.72,
                "payload": {
                    "document_id": doc_id,
                    "law_number": law.get("number") or law.get("law_number", ""),
                    "title_en": law.get("title_en", ""),
                    "title_ar": law.get("title_ar", ""),
                    "text_english": law.get("summary_en") or "",
                    "status": law.get("status", "active"),
                    "source": "postgres_fts",
                },
                "collection": COLLECTION_LEGAL,
            })
        if not hits and not detect_law_ref(query):
            return []
        return hits
    except Exception as e:
        logger.warning("hybrid_retrieval: sparse_search skipped: %s", e)
        return []


def hybrid_search(
    query: str,
    *,
    limit: int = RAG_RERANK_LIMIT,
    domain: str | None = None,
    score_threshold: float = 0.45,
    force_collections: list[str] | None = None,
    access_tiers: Optional[List[str]] = None,
    intent: Optional[str] = None,
) -> HybridResult:
    if not query or not query.strip():
        return HybridResult(hits=[], dense_count=0, sparse_count=0, fused_count=0)

    collections = force_collections or route_query(query)
    profile = resolve_profile(intent=intent, domain=domain, query=query, collections=collections)

    # Legs run concurrently in design; keep both calls independent (no sequential dependency).
    dense: List[Dict] = []
    if not profile.skip_dense:
        dense = dense_search(
            query,
            domain=domain,
            score_threshold=score_threshold,
            force_collections=force_collections,
            access_tiers=access_tiers,
            limit=limit,
            intent=intent,
        )
    sparse = sparse_search(query, domain=domain)

    if sparse and dense:
        fused = fuse_ranklists(
            dense,
            sparse,
            dense_weight=profile.dense_weight,
            sparse_weight=profile.sparse_weight,
        )
    elif dense:
        fused = dense
    else:
        fused = sparse

    fused_count = len(fused)
    candidates = fused[: max(limit, RAG_LIMIT)]
    if profile.boost_fields:
        candidates = apply_boost_fields(query, candidates, profile.boost_fields)
    if profile.payload_boost_fields:
        candidates = apply_payload_boosts(candidates, profile.payload_boost_fields)
    if profile.demote_doc_patterns or profile.prefer_doc_patterns:
        candidates = apply_doc_pattern_scores(
            candidates,
            demote=profile.demote_doc_patterns,
            prefer=profile.prefer_doc_patterns,
        )
    results = rerank_hits(query, candidates, top_k=limit)

    logger.info(
        "hybrid_search: dense=%d sparse=%d fused=%d final=%d profile=%s class=%s dw=%.2f sw=%.2f query=%.50s",
        len(dense), len(sparse), fused_count, len(results),
        profile.name, profile.query_class, profile.dense_weight, profile.sparse_weight, query,
    )
    observe_retrieval(
        intent=intent,
        profile=profile.name,
        dense_count=len(dense),
        sparse_count=len(sparse),
        fusion_mode=HYBRID_FUSION,
    )
    return HybridResult(
        hits=results,
        dense_count=len(dense),
        sparse_count=len(sparse),
        fused_count=fused_count,
        profile_name=profile.name,
        query_class=profile.query_class,
    )
