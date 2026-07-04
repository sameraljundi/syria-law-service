"""Resolve legislation_master query_aliases to canonical document IDs."""
from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

MANIFEST_PATH = os.getenv("LEGISLATION_MANIFEST", "data/legislation_master.json")

_LAW_REF_RE = re.compile(
    r"(?:"
    r"(?:law|decree|legislation|investment\s+law|قانون|مرسوم)"
    r"(?:\s+\S+){0,4}?"
    r"\s*(?:رقم|#|№)?\s*(\d+)\s*(?:/|لعام|\s+of\s+|\s*[/\\]\s*)?\s*(\d{4})"
    r")",
    re.I,
)


@lru_cache(maxsize=1)
def _alias_index() -> Dict[str, str]:
    """normalized alias -> canonical_id"""
    path = Path(MANIFEST_PATH)
    if not path.is_file():
        logger.warning("alias_resolver: manifest not found at %s", path)
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("alias_resolver: failed to load manifest: %s", e)
        return {}

    index: Dict[str, str] = {}
    for doc in data.get("documents") or []:
        if not isinstance(doc, dict):
            continue
        cid = doc.get("canonical_id")
        if not cid:
            continue
        keys = set()
        num = str(doc.get("law_number", "")).strip()
        year = str(doc.get("year", "")).strip()
        if num and year:
            keys.add(f"{num}/{year}")
            keys.add(f"law {num}/{year}")
            keys.add(f"قانون {num}/{year}")
            keys.add(f"decree {num}/{year}")
        for alias in doc.get("query_aliases") or []:
            if alias:
                keys.add(str(alias))
        title_en = (doc.get("title_en") or "").strip()
        title_ar = (doc.get("title_ar") or "").strip()
        if title_en:
            keys.add(title_en)
        if title_ar:
            keys.add(title_ar)
        for k in keys:
            norm = _normalize(k)
            if norm:
                index[norm] = str(cid)
    logger.info("alias_resolver: indexed %d aliases", len(index))
    return index


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def resolve_canonical_id(query: str) -> Optional[str]:
    """Best-effort canonical_id from query text or aliases."""
    if not query:
        return None
    idx = _alias_index()
    qnorm = _normalize(query)
    if qnorm in idx:
        return idx[qnorm]

    m = _LAW_REF_RE.search(query)
    if m:
        num, year = m.group(1), m.group(2)
        for key in (f"{num}/{year}", f"law {num}/{year}", f"قانون {num}/{year}"):
            cid = idx.get(_normalize(key))
            if cid:
                return cid

    # Substring match on aliases (longest first)
    for alias, cid in sorted(idx.items(), key=lambda x: len(x[0]), reverse=True):
        if len(alias) >= 6 and alias in qnorm:
            return cid
    return None


def resolve_canonical_ids(query: str, limit: int = 5) -> List[str]:
    primary = resolve_canonical_id(query)
    if primary:
        return [primary]
    return []
