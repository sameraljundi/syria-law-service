"""Case law retrieval (Court of Cassation judgments) for orchestrator tools."""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

import httpx

from tools.qdrant_connect import qdrant_http_headers, qdrant_url as _qdrant_base_url
from tools.rag_search import embed

logger = logging.getLogger(__name__)

COLLECTION = os.getenv("QDRANT_COLLECTION", "sovereign_legal_nodes")
CASE_LIMIT = int(os.getenv("RAG_CASE_CONTEXT_LIMIT", "2"))

_JURISPRUDENCE_MARKERS = (
    "سوابق", "قضائي", "قضائية", "نقض", "محكمة النقض", "حكم نقض",
    "jurisprudence", "case law", "precedent", "judgment", "cassation",
    "how courts treat", "كيف تعامل المحاكم", "اجتهاد",
)


def should_retrieve_case_law(query: str) -> bool:
    q = query.lower()
    return any(m in q or m in query for m in _JURISPRUDENCE_MARKERS)


def search_case_law(
    query: str,
    *,
    domain: str | None = None,
    limit: int = CASE_LIMIT,
    statute_ids: Optional[List[str]] = None,
    article_numbers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if os.getenv("RAG_ENABLE_CASE_LAW", "1").lower() in ("0", "false", "no"):
        return {"tool": "search_case_law", "hits": []}
    compliance_domains = ("labor", "criminal", "financial", "commercial")
    if domain not in compliance_domains and not should_retrieve_case_law(query):
        return {"tool": "search_case_law", "hits": []}

    try:
        vec = embed(query)
        must: List[Dict[str, Any]] = [
            {"key": "status", "match": {"any": ["in_force", "amended", "active"]}},
            {"key": "document_type", "match": {"value": "case_law"}},
        ]
        if domain:
            must.append({"key": "domain", "match": {"value": domain}})
        # Payload links: statute_ids[] / article_numbers[] when present on judgments
        should: List[Dict[str, Any]] = []
        for sid in statute_ids or []:
            should.append({"key": "statute_ids", "match": {"any": [str(sid)]}})
        for art in article_numbers or []:
            should.append({"key": "article_numbers", "match": {"any": [str(art)]}})
        filt: Dict[str, Any] = {"must": must}
        if should:
            filt["should"] = should
            filt["min_should_match"] = 1
        payload = {
            "vector": vec,
            "limit": limit,
            "with_payload": True,
            "filter": filt,
        }
        with httpx.Client(timeout=float(os.getenv("RAG_QDRANT_TIMEOUT", "30"))) as client:
            r = client.post(
                f"{_qdrant_base_url()}/collections/{COLLECTION}/points/search",
                json=payload,
                headers=qdrant_http_headers(),
            )
            r.raise_for_status()
            hits = r.json().get("result", [])
        for h in hits:
            h["collection"] = COLLECTION
        return {"tool": "search_case_law", "hits": hits}
    except Exception as e:
        logger.error("search_case_law failed: %s", e)
        return {"tool": "search_case_law", "hits": [], "error": str(e)}
