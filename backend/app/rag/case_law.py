# backend/app/rag/case_law.py
"""Retrieve Court of Cassation GA judgments (case_law document_type)."""

import json
import os
import re
import urllib.request

_QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
_COLLECTION = "sovereign_legal_nodes"
_CASE_LIMIT = int(os.getenv("RAG_CASE_CONTEXT_LIMIT", "2"))

SUBJECT_STATUTE_LINKS: dict[str, str] = {
    "Evidence Law": "SYR_LAW_359_1947_EVIDENCE",
    "Arbitration Law": "SYR_LAW_4_2008_ARBITRATION",
    "Arbitration": "SYR_LAW_4_2008_ARBITRATION",
}

STATUTE_SUBJECT_LINKS: dict[str, str] = {v: k for k, v in SUBJECT_STATUTE_LINKS.items() if k != "Arbitration"}

_QUERY_SUBJECT_ALIASES: dict[str, str] = {
    "evidence law": "Evidence Law",
    "law of evidence": "Evidence Law",
    "evidence code": "Evidence Law",
    "قانون البينات": "Evidence Law",
    "البينات": "Evidence Law",
    "الإثبات": "Evidence Law",
    "اثبات": "Evidence Law",
    "arbitration law": "Arbitration Law",
    "arbitration": "Arbitration Law",
    "التحكيم": "Arbitration Law",
    "تحكيم": "Arbitration Law",
}


_JURISPRUDENCE_MARKERS = (
    "سوابق", "قضائي", "قضائية", "نقض", "محكمة النقض", "حكم نقض",
    "jurisprudence", "case law", "precedent", "judgment", "cassation",
)


def should_retrieve_case_law(
    query: str,
    *,
    subject_area: str | None = None,
    topic_doc: str | None = None,
) -> bool:
    """Only pull GA judgments when the query asks for jurisprudence or a linked subject."""
    if subject_area or topic_doc:
        return True
    q = query.lower()
    return any(m in q or m in query for m in _JURISPRUDENCE_MARKERS)


def resolve_subject_area(query: str, linked_statute: str | None = None) -> str | None:
    if linked_statute and linked_statute in STATUTE_SUBJECT_LINKS:
        return STATUTE_SUBJECT_LINKS[linked_statute]
    q = query.lower()
    for phrase, subject in _QUERY_SUBJECT_ALIASES.items():
        if phrase.lower() in q or phrase in query:
            return subject
    return None


def case_law_citation(payload: dict, lang: str = "en") -> str:
    if lang == "ar":
        title = payload.get("title_ar") or payload.get("title_en") or payload.get("document_id", "")
        area = payload.get("subject_area") or ""
        return f"{title} — {area}" if area else title
    title = payload.get("title_en") or payload.get("title_ar") or payload.get("document_id", "")
    return title


def _status_filter() -> list:
    return [{"key": "status", "match": {"any": ["in_force", "amended"]}}]


def _qdrant_case_search(
    vector: list,
    *,
    subject_area: str | None = None,
    linked_statute: str | None = None,
    limit: int = _CASE_LIMIT,
) -> list:
    must = _status_filter() + [{"key": "document_type", "match": {"value": "case_law"}}]
    if subject_area:
        must.append({"key": "subject_area", "match": {"value": subject_area}})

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
            return json.loads(resp.read().decode("utf-8")).get("result", [])
    except Exception as e:
        print(f">>> [CASE LAW] Search failed: {e}")
        return []


def retrieve_case_law(
    vector: list,
    query: str,
    *,
    subject_area: str | None = None,
    linked_statute: str | None = None,
    limit: int | None = None,
) -> list:
    if os.getenv("RAG_ENABLE_CASE_LAW", "true").lower() in ("0", "false", "no"):
        return []

    limit = limit or _CASE_LIMIT
    subject = subject_area or resolve_subject_area(query, linked_statute)
    hits = _qdrant_case_search(vector, subject_area=subject, linked_statute=linked_statute, limit=limit)

    if not hits and subject and linked_statute:
        hits = _qdrant_case_search(vector, subject_area=subject, limit=limit)

    if not hits and linked_statute:
        hits = _qdrant_case_search(vector, linked_statute=linked_statute, limit=limit)

    if not hits and subject:
        hits = _qdrant_case_search(vector, subject_area=subject, limit=limit)

    if hits:
        print(
            f">>> [CASE LAW] Retrieved {len(hits)} judgment(s)"
            + (f" subject={subject}" if subject else "")
            + (f" statute={linked_statute}" if linked_statute else "")
        )
    return hits


def merge_statute_and_case_hits(statutory: list, case_hits: list) -> list:
    """Statute chunks first, then case law — dedupe by unique point ID."""
    seen = set()
    merged = []
    for hit in statutory + case_hits:
        p = hit.get("payload", {})
        hit_id = hit.get("id")
        if hit_id is not None:
            key = hit_id
        else:
            doc_id = p.get("document_id") or p.get("judgment_number")
            art_num = p.get("article_number") or p.get("chunk_index") or id(hit)
            key = (doc_id, str(art_num))
            
        if key in seen:
            continue
        seen.add(key)
        merged.append(hit)
    return merged
