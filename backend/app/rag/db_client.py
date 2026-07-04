import json
import urllib.request
import os

_QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")
_COLLECTION = "sovereign_legal_nodes"
_SEARCH_LIMIT = 20

def _status_filter() -> list:
    return [{"key": "status", "match": {"any": ["in_force", "amended"]}}]

def qdrant_search(
    query_vector: list,
    domain: str | None,
    *,
    overview_only: bool = False,
    limit: int = _SEARCH_LIMIT,
) -> list:
    must = _status_filter()
    if domain:
        must.append({"key": "domain", "match": {"value": domain}})
    if overview_only:
        must.append({"key": "article_number", "match": {"value": "overview"}})
    payload = {
        "vector": query_vector,
        "limit": limit,
        "with_payload": True,
        "filter": {"must": must},
    }
    req = urllib.request.Request(
        f"{_QDRANT_URL}/collections/{_COLLECTION}/points/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8")).get("result", [])

def qdrant_search_document(
    query_vector: list,
    document_id: str,
    *,
    overview_only: bool = False,
    limit: int = _SEARCH_LIMIT,
) -> list:
    must = _status_filter() + [{"key": "document_id", "match": {"value": document_id}}]
    if overview_only:
        must.append({"key": "article_number", "match": {"value": "overview"}})
    payload = {
        "vector": query_vector,
        "limit": limit,
        "with_payload": True,
        "filter": {"must": must},
    }
    req = urllib.request.Request(
        f"{_QDRANT_URL}/collections/{_COLLECTION}/points/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8")).get("result", [])

def qdrant_search_documents(
    query_vector: list,
    document_ids: list[str],
    *,
    overview_only: bool = False,
    limit: int = _SEARCH_LIMIT,
) -> list:
    must = _status_filter() + [{"key": "document_id", "match": {"any": document_ids}}]
    if overview_only:
        must.append({"key": "article_number", "match": {"value": "overview"}})
    payload = {
        "vector": query_vector,
        "limit": limit,
        "with_payload": True,
        "filter": {"must": must},
    }
    req = urllib.request.Request(
        f"{_QDRANT_URL}/collections/{_COLLECTION}/points/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8")).get("result", [])
