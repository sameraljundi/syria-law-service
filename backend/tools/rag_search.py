"""
rag_search.py — thin wrapper over hybrid_retrieval for backward compatibility.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from tools.hybrid_retrieval import (
    RAG_RERANK_LIMIT,
    detect_law_ref,
    embed,
    hybrid_search,
)

logger = logging.getLogger(__name__)


def access_tiers_from_metadata(metadata: Optional[Dict[str, Any]] = None) -> Optional[List[str]]:
    """Map request metadata to Qdrant access_tier filter (tenant-scoped retrieval)."""
    if not metadata:
        return None
    explicit = metadata.get("access_tiers")
    if explicit:
        return [str(t) for t in explicit]
    tenant = metadata.get("tenant_id")
    if tenant:
        try:
            from tools.tenant_access import access_tiers_for_tenant
            configured = access_tiers_for_tenant(str(tenant))
            if configured:
                return configured
        except Exception:
            pass
        return ["public", str(tenant)]
    return None


def search(
    query: str,
    limit: int = RAG_RERANK_LIMIT,
    domain: str | None = None,
    score_threshold: float = 0.45,
    force_collections: list[str] | None = None,
    *,
    precomputed_hits: Optional[List[Dict]] = None,
    access_tiers: Optional[List[str]] = None,
    intent: Optional[str] = None,
    **kwargs: Any,
) -> List[Dict]:
    if precomputed_hits is not None:
        return precomputed_hits[:limit]

    if not query or not query.strip():
        logger.warning("rag_search.search called with empty query")
        return []

    try:
        result = hybrid_search(
            query,
            limit=limit,
            domain=domain,
            score_threshold=score_threshold,
            force_collections=force_collections,
            access_tiers=access_tiers,
            intent=intent or kwargs.get("intent"),
        )
        if not result.hits:
            logger.warning("rag_search: 0 results (domain=%s, query=%.60s)", domain, query)
        for hit in result.hits:
            hit["_hybrid_stats"] = {
                "dense_count": result.dense_count,
                "sparse_count": result.sparse_count,
                "fused_count": result.fused_count,
            }
        return result.hits
    except Exception as e:
        logger.error("rag_search.search failed: %s", e)
        return [{"error": str(e), "note": "Qdrant RAG search failed"}]


def search_with_stats(
    query: str,
    **kwargs: Any,
) -> tuple[List[Dict], Dict[str, int]]:
    """Return hits plus hybrid fusion counts for tool_result metadata."""
    if kwargs.get("precomputed_hits") is not None:
        hits = kwargs["precomputed_hits"][: kwargs.get("limit", RAG_RERANK_LIMIT)]
        return hits, {"dense_count": 0, "sparse_count": 0, "fused_count": len(hits)}
    result = hybrid_search(
        query,
        limit=kwargs.get("limit", RAG_RERANK_LIMIT),
        domain=kwargs.get("domain"),
        score_threshold=kwargs.get("score_threshold", 0.45),
        force_collections=kwargs.get("force_collections"),
        access_tiers=kwargs.get("access_tiers"),
        intent=kwargs.get("intent"),
    )
    for hit in result.hits:
        hit["_hybrid_stats"] = {
            "dense_count": result.dense_count,
            "sparse_count": result.sparse_count,
            "fused_count": result.fused_count,
        }
    stats = {
        "dense_count": result.dense_count,
        "sparse_count": result.sparse_count,
        "fused_count": result.fused_count,
    }
    return result.hits, stats
