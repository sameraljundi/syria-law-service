"""
Deprecated shim — memory now lives in orchestrator.memory_store (Qdrant user_memories).

External mem0 on :7437 is no longer used by the 8010 orchestrator.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from orchestrator.memory_store import retrieve_memories


def search_memory(session_id: str, query: str, limit: int = 5) -> List[Dict]:
    """Backward-compatible alias; session_id treated as user_id when no user_id field."""
    hits = retrieve_memories(user_id=session_id, query=query, k=limit)
    return [{"memory": h.get("text", ""), **h} for h in hits]


def add_memory(session_id: str, content: str, metadata: Optional[Dict] = None) -> Dict:
    from orchestrator.memory_store import write_interaction

    write_interaction(session_id, content, route="manual", metadata=metadata)
    return {"status": "ok"}


def get_session_memories(session_id: str) -> List[Dict]:
    return search_memory(session_id, query="", limit=20)


def delete_session_memories(session_id: str) -> Dict:
    return {"status": "not_implemented", "session_id": session_id}
