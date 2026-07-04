# backend/app/memory/store.py
"""
Long-term, cross-session semantic memory (Mem0-style) on Qdrant + BGE-M3.

Two write paths (hybrid extraction):
  1. Hot path  — write_interaction(): deterministic episodic capture, no LLM cost.
  2. Background — consolidate_async(): LLM extracts atomic facts and dedups them
                  against existing memories. Runs in a daemon thread so it never
                  blocks the user response.

Retrieval — retrieve_memories(): vector search scoped to a user_id.
"""

import json
import os
import threading
import time
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

from .embeddings import embed

QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
MEM_COLLECTION = "user_memories"
VECTOR_SIZE = 1024  # BGE-M3 output dimension
DEDUP_THRESHOLD = 0.92  # cosine score above which a fact is considered a duplicate

_client = None
_collection_ready = False


def _qdrant() -> QdrantClient:
    global _client
    if _client is None:
        _client = QdrantClient(url=QDRANT_URL)
    return _client


def ensure_collection() -> None:
    """Create the user_memories collection if it does not already exist."""
    global _collection_ready
    if _collection_ready:
        return
    try:
        client = _qdrant()
        if not client.collection_exists(MEM_COLLECTION):
            client.create_collection(
                collection_name=MEM_COLLECTION,
                vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
            )
            print(f">>> [MEMORY] Created Qdrant collection '{MEM_COLLECTION}'")
        _collection_ready = True
    except Exception as e:
        print(f">>> [MEMORY] ensure_collection failed: {e}")


def _user_filter(user_id: str) -> Filter:
    return Filter(must=[FieldCondition(key="user_id", match=MatchValue(value=user_id))])


# ──────────────────────────────────────────────────────────────────────────
# Retrieval
# ──────────────────────────────────────────────────────────────────────────
def retrieve_memories(user_id: str, query: str, k: int = 5) -> list[dict]:
    """Return the top-k memories most relevant to the query for this user."""
    if not user_id:
        return []
    ensure_collection()
    try:
        result = _qdrant().query_points(
            collection_name=MEM_COLLECTION,
            query=embed(query),
            query_filter=_user_filter(user_id),
            limit=k,
            with_payload=True,
        )
        return [
            {
                "text": p.payload.get("text", ""),
                "type": p.payload.get("type", "fact"),
                "score": p.score,
            }
            for p in result.points
        ]
    except Exception as e:
        print(f">>> [MEMORY] retrieve failed: {e}")
        return []


def format_memory_block(memories: list[dict], lang: str = "en") -> str:
    """Render retrieved memories into a system-prompt-ready string."""
    if not memories:
        return ""
    lines = [f"- {m['text']}" for m in memories if m.get("text")]
    if not lines:
        return ""
    return "\n".join(lines)


# ──────────────────────────────────────────────────────────────────────────
# Write path 1: deterministic episodic capture (hot path, no LLM)
# ──────────────────────────────────────────────────────────────────────────
def _upsert(user_id: str, text: str, mem_type: str, metadata: dict | None = None) -> None:
    payload = {
        "user_id": user_id,
        "text": text,
        "type": mem_type,
        "timestamp": time.time(),
    }
    if metadata:
        payload.update(metadata)
    _qdrant().upsert(
        collection_name=MEM_COLLECTION,
        points=[PointStruct(id=str(uuid.uuid4()), vector=embed(text), payload=payload)],
    )


def write_interaction(user_id: str, query: str, route: str, state: dict) -> None:
    """
    Deterministic capture of a single turn. Stores an episodic summary plus any
    structured facts the agents already extracted (capital, sector, persona).
    """
    if not user_id:
        return
    ensure_collection()
    try:
        # Episodic memory of the topic discussed
        _upsert(
            user_id,
            f"User asked about: {query.strip()[:300]} (handled by {route})",
            mem_type="interaction",
        )

        # Structured facts — deduped so they don't pile up across turns
        capital = state.get("capital_size_usd", 0.0)
        if capital and capital > 0:
            _upsert_fact(user_id, f"The investor's stated capital is approximately ${capital:,.0f}.")

        sector = state.get("target_sector")
        if sector:
            _upsert_fact(user_id, f"The investor is interested in the {sector} sector.")

        persona = state.get("user_persona")
        if persona:
            _upsert_fact(user_id, f"The user's persona is: {persona}.")

    except Exception as e:
        print(f">>> [MEMORY] write_interaction failed: {e}")


def _upsert_fact(user_id: str, text: str) -> None:
    """Upsert a typed fact, skipping if a near-duplicate already exists."""
    try:
        result = _qdrant().query_points(
            collection_name=MEM_COLLECTION,
            query=embed(text),
            query_filter=_user_filter(user_id),
            limit=1,
            with_payload=False,
        )
        if result.points and result.points[0].score >= DEDUP_THRESHOLD:
            return  # already known
        _upsert(user_id, text, mem_type="fact")
    except Exception as e:
        print(f">>> [MEMORY] _upsert_fact failed: {e}")


# ──────────────────────────────────────────────────────────────────────────
# Write path 2: LLM fact extraction + consolidation (background, async)
# ──────────────────────────────────────────────────────────────────────────
_EXTRACT_PROMPT = """You extract durable facts about an investor from a conversation turn.
Return ONLY a JSON array of short, atomic fact strings worth remembering long-term
(goals, constraints, sector, capital, nationality, risk appetite, entity preferences).
Ignore transient or procedural details. If nothing is worth saving, return [].

User message: {query}

Assistant reply: {reply}

JSON array:"""


def consolidate_async(user_id: str, query: str, reply: str) -> None:
    """Fire-and-forget LLM extraction + dedup. Never blocks the caller."""
    if not user_id:
        return
    threading.Thread(
        target=_consolidate, args=(user_id, query, reply), daemon=True
    ).start()


def _consolidate(user_id: str, query: str, reply: str) -> None:
    try:
        # Imported lazily to avoid a circular import with the agents package
        from app.agents.llm import get_llm

        ensure_collection()
        llm = get_llm(temperature=0.0)
        raw = llm.invoke(
            _EXTRACT_PROMPT.format(query=query[:1500], reply=reply[:1500])
        ).content

        facts = _parse_facts(raw)
        for fact in facts:
            _upsert_fact(user_id, fact)
        if facts:
            print(f">>> [MEMORY] Consolidated {len(facts)} fact(s) for user {user_id}")
    except Exception as e:
        print(f">>> [MEMORY] consolidation failed: {e}")


def _parse_facts(raw: str) -> list[str]:
    """Robustly parse a JSON array of fact strings from noisy LLM output."""
    raw = raw.strip()
    start, end = raw.find("["), raw.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        data = json.loads(raw[start : end + 1])
        return [str(f).strip() for f in data if isinstance(f, (str, int, float)) and str(f).strip()][:10]
    except Exception:
        return []
