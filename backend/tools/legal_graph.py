"""Graph-style legal tools backed by Qdrant payload fields."""
from __future__ import annotations

import logging
import os
from collections import deque
from typing import Any, Dict, List, Optional, Set

import httpx

from tools.qdrant_connect import qdrant_http_headers, qdrant_url as _qdrant_base_url

logger = logging.getLogger(__name__)

COLLECTION_LEGAL = os.getenv("QDRANT_COLLECTION", "sovereign_legal_nodes")
QDRANT_TIMEOUT = float(os.getenv("RAG_QDRANT_TIMEOUT", "30"))
AMENDMENT_CHAIN_MAX_DEPTH = int(os.getenv("AMENDMENT_CHAIN_MAX_DEPTH", "5"))

_IN_FORCE_STATUSES = frozenset({"in_force", "amended", "active"})


def _scroll(
    collection: str,
    must: List[Dict],
    *,
    limit: int = 20,
) -> List[Dict]:
    payload = {
        "filter": {"must": must},
        "limit": limit,
        "with_payload": True,
        "with_vector": False,
    }
    with httpx.Client(timeout=QDRANT_TIMEOUT) as client:
        r = client.post(
            f"{_qdrant_base_url()}/collections/{collection}/points/scroll",
            json=payload,
            headers=qdrant_http_headers(),
        )
        r.raise_for_status()
        points = r.json().get("result", {}).get("points", [])
    hits = []
    for pt in points:
        hits.append({"id": pt.get("id"), "payload": pt.get("payload", {}), "score": 1.0})
    return hits


def _resolve_document_id(document_id: str, query: str = "") -> str:
    if document_id:
        return document_id
    if not query:
        return ""
    try:
        from tools.alias_resolver import resolve_canonical_id
        return resolve_canonical_id(query) or ""
    except Exception:
        return ""


def get_article_by_id(
    document_id: str,
    article_number: str,
    *,
    collection: str = COLLECTION_LEGAL,
    query: str = "",
) -> Dict[str, Any]:
    """Fetch a precise article from Qdrant by document_id + article_number."""
    document_id = _resolve_document_id(document_id, query)
    if not document_id or not article_number:
        return {"tool": "get_article_by_id", "hits": [], "error": "missing document_id or article_number"}

    must = [
        {"key": "document_id", "match": {"value": document_id}},
        {"key": "article_number", "match": {"value": str(article_number)}},
    ]
    try:
        hits = _scroll(collection, must, limit=5)
        return {
            "tool": "get_article_by_id",
            "hits": hits,
            "document_id": document_id,
            "article_number": article_number,
        }
    except Exception as e:
        logger.error("get_article_by_id failed: %s", e)
        return {"tool": "get_article_by_id", "hits": [], "error": str(e)}


def _chain_node_from_payload(pl: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "document_id": pl.get("document_id"),
        "status": pl.get("status"),
        "amended_by": pl.get("amended_by") or [],
        "supersedes": pl.get("supersedes"),
        "title_en": pl.get("title_en") or pl.get("title_ar"),
    }


def get_amendment_chain(
    document_id: str,
    *,
    collection: str = COLLECTION_LEGAL,
    max_depth: int = AMENDMENT_CHAIN_MAX_DEPTH,
) -> Dict[str, Any]:
    """BFS walk of amended_by / supersedes links (depth-limited)."""
    if not document_id:
        return {"tool": "get_amendment_chain", "chain": [], "error": "missing document_id"}

    try:
        chain: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        queue: deque[tuple[str, int]] = deque([(document_id, 0)])

        while queue:
            doc_id, depth = queue.popleft()
            if doc_id in seen or depth > max_depth:
                continue
            seen.add(doc_id)

            hits = _scroll(collection, [{"key": "document_id", "match": {"value": doc_id}}], limit=3)
            if not hits:
                chain.append({"document_id": doc_id, "status": "unknown"})
                continue

            pl = hits[0].get("payload") or {}
            node = _chain_node_from_payload(pl)
            chain.append(node)

            for nxt in (pl.get("amended_by") or []):
                if isinstance(nxt, str) and nxt not in seen:
                    queue.append((nxt, depth + 1))
            supersedes = pl.get("supersedes")
            if isinstance(supersedes, str) and supersedes not in seen:
                queue.append((supersedes, depth + 1))

        return {"tool": "get_amendment_chain", "document_id": document_id, "chain": chain}
    except Exception as e:
        logger.error("get_amendment_chain failed: %s", e)
        return {"tool": "get_amendment_chain", "chain": [], "error": str(e)}


def check_law_status(document_id: str, *, collection: str = COLLECTION_LEGAL) -> Dict[str, Any]:
    """Return law status from Qdrant payload, with Postgres fallback."""
    if not document_id:
        return {"tool": "check_law_status", "in_force": False, "error": "missing document_id"}

    must = [{"key": "document_id", "match": {"value": document_id}}]
    try:
        hits = _scroll(collection, must, limit=1)
        if hits:
            status = (hits[0].get("payload") or {}).get("status", "unknown")
            in_force = str(status).lower() in _IN_FORCE_STATUSES
            return {
                "tool": "check_law_status",
                "document_id": document_id,
                "status": status,
                "in_force": in_force,
                "source": "qdrant",
            }

        from tools.pg_law_lookup import get_law_by_id
        law = get_law_by_id(document_id)
        if isinstance(law, dict) and not law.get("error"):
            status = law.get("status", "unknown")
            in_force = str(status).lower() in _IN_FORCE_STATUSES
            return {
                "tool": "check_law_status",
                "document_id": document_id,
                "status": status,
                "in_force": in_force,
                "source": "postgres",
            }

        return {
            "tool": "check_law_status",
            "document_id": document_id,
            "in_force": False,
            "status": "unknown",
        }
    except Exception as e:
        logger.error("check_law_status failed: %s", e)
        return {"tool": "check_law_status", "in_force": False, "error": str(e)}


def build_graph_facts(step_context: List[Dict]) -> List[Dict[str, Any]]:
    """Structured graph facts for synthesis (authoritative status/amendment data)."""
    from tools.schema_config import runtime_fields

    graph_fields = set(runtime_fields("graph"))
    facts: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def _graph_payload_fields(pl: Dict[str, Any]) -> Dict[str, Any]:
        return {k: pl.get(k) for k in graph_fields if pl.get(k) is not None}

    def _add(fact: Dict[str, Any]) -> None:
        key = f"{fact.get('law_id')}:{fact.get('article')}:{fact.get('source_tool')}"
        if key in seen:
            return
        seen.add(key)
        facts.append(fact)

    for step in step_context:
        tr = (step or {}).get("tool_result") or {}
        tool = tr.get("tool")
        if tool == "get_article_by_id":
            for hit in tr.get("hits") or []:
                pl = (hit or {}).get("payload") or {}
                extra = _graph_payload_fields(pl)
                _add({
                    "law_id": pl.get("document_id") or tr.get("document_id"),
                    "article": pl.get("article_number") or tr.get("article_number"),
                    "status": pl.get("status"),
                    "in_force": str(pl.get("status", "")).lower() in _IN_FORCE_STATUSES,
                    "amended_by": pl.get("amended_by") or [],
                    "source_tool": "get_article_by_id",
                    **{k: v for k, v in extra.items() if k not in ("document_id", "status", "amended_by")},
                })
        elif tool == "check_law_status":
            _add({
                "law_id": tr.get("document_id"),
                "article": None,
                "status": tr.get("status"),
                "in_force": tr.get("in_force"),
                "amended_by": [],
                "source_tool": "check_law_status",
                **{k: v for k, v in tr.items() if k in graph_fields and k not in ("document_id", "status", "tool")},
            })
        elif tool == "get_amendment_chain":
            for node in tr.get("chain") or []:
                if not isinstance(node, dict):
                    continue
                _add({
                    "law_id": node.get("document_id"),
                    "article": None,
                    "status": node.get("status"),
                    "in_force": str(node.get("status", "")).lower() in _IN_FORCE_STATUSES,
                    "amended_by": node.get("amended_by") or [],
                    "source_tool": "get_amendment_chain",
                    **{k: v for k, v in node.items() if k in graph_fields and k not in ("document_id", "status", "amended_by")},
                })
    return facts

