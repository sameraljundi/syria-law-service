# backend/app/rag/official_sources.py
"""Retrieve official gazette / decree instruments (Syrian Memory exports)."""

from __future__ import annotations

import json
import os
import re
import urllib.request

_QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
_COLLECTION = "sovereign_legal_nodes"
_OFFICIAL_LIMIT = int(os.getenv("RAG_OFFICIAL_CONTEXT_LIMIT", "2"))

_RECENT_YEAR_RE = re.compile(r"\b(202[4-9]|203\d)\b")


def should_search_official(query: str) -> bool:
    if os.getenv("RAG_ENABLE_OFFICIAL_SOURCES", "true").lower() in ("0", "false", "no"):
        return False
    q = query.lower()
    if _RECENT_YEAR_RE.search(query):
        return True
    hints = (
        "مرسوم", "قرار", "جريدة رسمية", "الجريدة الرسمية",
        "gazette", "decree", "decision", "2024", "2025", "2026",
        "post-2024", "بعد 2024", "الشرع", "transitional",
        "investment", "repatriation", "ownership", "salary", "wages", "tax", "exemption", "incentive",
        "استثمار", "تحويل", "ملكية", "أجور", "رواتب", "ضرائب", "إعفاء", "حوافز"
    )
    return any(h in q or h in query for h in hints)



def _status_filter() -> list:
    return [{"key": "status", "match": {"any": ["in_force", "amended"]}}]


def retrieve_official_sources(vector: list, query: str, limit: int | None = None) -> list:
    if not should_search_official(query):
        return []

    limit = limit or _OFFICIAL_LIMIT
    must = _status_filter() + [
        {"key": "document_type", "match": {"any": ["official_instrument", "official_gazette"]}},
    ]
    payload = {
        "vector": vector,
        "limit": limit,
        "with_payload": True,
        "filter": {"must": must},
    }
    req = urllib.request.Request(
        f"{_QDRANT_URL}/collections/{_COLLECTION}/points/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            hits = json.loads(resp.read().decode("utf-8")).get("result", [])
    except Exception as e:
        print(f">>> [OFFICIAL] Search failed: {e}")
        return []

    if hits:
        print(f">>> [OFFICIAL] Retrieved {len(hits)} official source chunk(s)")
    return hits
