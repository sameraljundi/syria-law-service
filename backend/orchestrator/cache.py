"""In-memory LRU caches for retrieval hits and FAQ synthesis."""
from __future__ import annotations

import hashlib
import os
import re
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

RETRIEVAL_TTL_SEC = int(os.getenv("RAG_CACHE_TTL_SEC", "3600"))
RETRIEVAL_MAX = int(os.getenv("RAG_CACHE_MAX_ENTRIES", "256"))
FAQ_CACHE_MAX = int(os.getenv("FAQ_CACHE_MAX_ENTRIES", "32"))


def _normalize_query(query: str) -> str:
    q = re.sub(r"\s+", " ", (query or "").strip().lower())
    return q


def _cache_key(query: str, intent: str, domain: Optional[str]) -> str:
    raw = f"{_normalize_query(query)}|{intent}|{domain or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


class _LRUCache:
    def __init__(self, max_entries: int, ttl_sec: int):
        self._max = max_entries
        self._ttl = ttl_sec
        self._data: OrderedDict[str, Tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        row = self._data.get(key)
        if not row:
            return None
        ts, value = row
        if time.time() - ts > self._ttl:
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: Any) -> None:
        self._data[key] = (time.time(), value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)


_retrieval_cache = _LRUCache(RETRIEVAL_MAX, RETRIEVAL_TTL_SEC)
_faq_cache = _LRUCache(FAQ_CACHE_MAX, RETRIEVAL_TTL_SEC)

# Top normalized FAQ queries (register company, banking license, etc.)
FAQ_QUERIES = frozenset({
    _normalize_query("What are the steps to register a company in Syria?"),
    _normalize_query("كيف أسجل شركة في سوريا؟"),
    _normalize_query("How do I obtain a banking license in Syria?"),
    _normalize_query("ما هي خطوات الحصول على ترخيص مصرفي؟"),
    _normalize_query("What permits are required to operate in the telecom sector?"),
    _normalize_query("ما الإجراءات المطلوبة لإنشاء شركة اتصالات؟"),
})


def get_retrieval_cache(query: str, intent: str, domain: Optional[str]) -> Optional[List[Dict]]:
    if os.getenv("RAG_CACHE_DISABLE", "0").lower() in ("1", "true", "yes"):
        return None
    return _retrieval_cache.get(_cache_key(query, intent, domain))


def set_retrieval_cache(
    query: str,
    intent: str,
    domain: Optional[str],
    hits: List[Dict],
) -> None:
    if os.getenv("RAG_CACHE_DISABLE", "0").lower() in ("1", "true", "yes"):
        return
    _retrieval_cache.set(_cache_key(query, intent, domain), hits)


def get_faq_synthesis(query: str) -> Optional[Dict[str, Any]]:
    if _normalize_query(query) not in FAQ_QUERIES:
        return None
    return _faq_cache.get(_normalize_query(query))


def set_faq_synthesis(query: str, output: Dict[str, Any]) -> None:
    if _normalize_query(query) not in FAQ_QUERIES:
        return
    _faq_cache.set(_normalize_query(query), output)


ENVELOPE_MAX = int(os.getenv("ENVELOPE_CACHE_MAX_ENTRIES", "128"))
ENVELOPE_TTL_SEC = int(os.getenv("ENVELOPE_CACHE_TTL_SEC", "3600"))
MANIFEST_VERSION = os.getenv("MANIFEST_SCHEMA_VERSION", "1")

_envelope_cache = _LRUCache(ENVELOPE_MAX, ENVELOPE_TTL_SEC)


def _envelope_fingerprint(
    document_ids: Optional[List[str]],
    law_ids: Optional[List[str]],
    domain: Optional[str],
    plan_profile: Optional[str],
) -> str:
    docs = ",".join(sorted({str(d) for d in (document_ids or []) if d}))
    laws = ",".join(sorted({str(l) for l in (law_ids or []) if l}))
    return f"{docs}|{laws}|{domain or ''}|{plan_profile or ''}|{MANIFEST_VERSION}"


def _envelope_key(
    query: str,
    lang: str,
    document_ids: Optional[List[str]],
    law_ids: Optional[List[str]],
    domain: Optional[str],
    plan_profile: Optional[str],
) -> str:
    fp = _envelope_fingerprint(document_ids, law_ids, domain, plan_profile)
    raw = f"{_normalize_query(query)}|{lang}|{fp}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def get_envelope_cache(
    query: str,
    *,
    lang: str = "en",
    document_ids: Optional[List[str]] = None,
    law_ids: Optional[List[str]] = None,
    domain: Optional[str] = None,
    plan_profile: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if os.getenv("ENVELOPE_CACHE_DISABLE", "0").lower() in ("1", "true", "yes"):
        return None
    return _envelope_cache.get(
        _envelope_key(query, lang, document_ids, law_ids, domain, plan_profile)
    )


def set_envelope_cache(
    query: str,
    value: Dict[str, Any],
    *,
    lang: str = "en",
    document_ids: Optional[List[str]] = None,
    law_ids: Optional[List[str]] = None,
    domain: Optional[str] = None,
    plan_profile: Optional[str] = None,
) -> None:
    if os.getenv("ENVELOPE_CACHE_DISABLE", "0").lower() in ("1", "true", "yes"):
        return
    if not isinstance(value, dict):
        return
    _envelope_cache.set(
        _envelope_key(query, lang, document_ids, law_ids, domain, plan_profile),
        value,
    )


def invalidate_envelope_cache() -> None:
    """Drop all envelope entries (call on manifest/schema version change)."""
    _envelope_cache._data.clear()

