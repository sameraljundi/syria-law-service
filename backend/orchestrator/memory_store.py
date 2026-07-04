"""
Long-term user memory for the 8010 orchestrator.

Uses Qdrant collection `user_memories` (same as Stack B) with Ollama BGE-M3
embeddings — no in-process torch, consistent with tools/rag_search.py.

Enable/disable: ENABLE_USER_MEMORY=1 (default). Requires QDRANT_URL + Ollama.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx

from tools.embeddings import embed_text
from tools.qdrant_connect import qdrant_http_headers, qdrant_url as _qdrant_base_url

logger = logging.getLogger(__name__)

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
MEM_COLLECTION = os.getenv("USER_MEMORIES_COLLECTION", "user_memories")
VECTOR_SIZE = 1024
EMBED_TIMEOUT = float(os.getenv("RAG_EMBED_TIMEOUT", "90"))
QDRANT_TIMEOUT = float(os.getenv("RAG_QDRANT_TIMEOUT", "30"))

_collection_ready = False
_collection_lock = threading.Lock()


def _enabled() -> bool:
    return os.getenv("ENABLE_USER_MEMORY", "1").lower() in ("1", "true", "yes")


def _embed(text: str) -> List[float]:
    return embed_text(text)


def _ensure_collection() -> None:
    global _collection_ready
    if _collection_ready or not _enabled():
        return
    with _collection_lock:
        if _collection_ready:
            return
        try:
            hdrs = qdrant_http_headers()
            with httpx.Client(timeout=QDRANT_TIMEOUT) as client:
                r = client.get(f"{_qdrant_base_url()}/collections/{MEM_COLLECTION}", headers=hdrs)
                if r.status_code == 404:
                    client.put(
                        f"{_qdrant_base_url()}/collections/{MEM_COLLECTION}",
                        json={
                            "vectors": {
                                "size": VECTOR_SIZE,
                                "distance": "Cosine",
                            }
                        },
                        headers=hdrs,
                    ).raise_for_status()
                    logger.info("Created Qdrant collection %s", MEM_COLLECTION)
            _collection_ready = True
        except Exception as e:
            logger.warning("user memory collection init failed: %s", e)


def retrieve_memories(user_id: str, query: str, k: int = 5) -> List[Dict[str, Any]]:
    """Semantic search over stored facts for this user."""
    if not _enabled() or not user_id or user_id in ("guest", "anonymous", "default"):
        return []
    _ensure_collection()
    try:
        vec = _embed(query)
        payload = {
            "vector": vec,
            "limit": k,
            "with_payload": True,
            "filter": {
                "must": [{"key": "user_id", "match": {"value": user_id}}],
            },
        }
        with httpx.Client(timeout=QDRANT_TIMEOUT) as client:
            hdrs = qdrant_http_headers()
            r = client.post(
                f"{_qdrant_base_url()}/collections/{MEM_COLLECTION}/points/search",
                json=payload,
                headers=hdrs,
            )
            r.raise_for_status()
            hits = r.json().get("result", [])
        return [
            {
                "text": (h.get("payload") or {}).get("text", ""),
                "type": (h.get("payload") or {}).get("type", "fact"),
                "score": h.get("score", 0.0),
            }
            for h in hits
            if (h.get("payload") or {}).get("text")
        ]
    except Exception as e:
        logger.warning("retrieve_memories failed for user=%s: %s", user_id, e)
        return []


def format_memory_block(memories: List[Dict[str, Any]]) -> str:
    if not memories:
        return ""
    lines = [f"- {m['text']}" for m in memories if m.get("text")]
    return "\n".join(lines)


def _upsert(user_id: str, text: str, mem_type: str, metadata: Optional[Dict] = None) -> None:
    _ensure_collection()
    payload: Dict[str, Any] = {
        "user_id": user_id,
        "text": text,
        "type": mem_type,
        "timestamp": time.time(),
    }
    if metadata:
        payload.update(metadata)
    point = {
        "id": str(uuid.uuid4()),
        "vector": _embed(text),
        "payload": payload,
    }
    with httpx.Client(timeout=QDRANT_TIMEOUT) as client:
        client.put(
            f"{_qdrant_base_url()}/collections/{MEM_COLLECTION}/points?wait=true",
            json={"points": [point]},
            headers=qdrant_http_headers(),
        ).raise_for_status()


def write_interaction(
    user_id: str,
    query: str,
    route: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Deterministic episodic capture after a successful turn (no LLM cost)."""
    if not _enabled() or not user_id or user_id in ("guest", "anonymous"):
        return
    try:
        meta = metadata or {}
        persona = meta.get("persona", "")
        suffix = f" (persona={persona})" if persona else ""
        _upsert(
            user_id,
            f"User asked about: {query.strip()[:300]} (route={route}){suffix}",
            mem_type="interaction",
            metadata=meta,
        )
    except Exception as e:
        logger.warning("write_interaction failed for user=%s: %s", user_id, e)


def write_interaction_async(
    user_id: str,
    query: str,
    route: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    threading.Thread(
        target=write_interaction,
        args=(user_id, query, route, metadata),
        daemon=True,
    ).start()
