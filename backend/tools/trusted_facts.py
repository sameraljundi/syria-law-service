"""Curated trusted facts for thin-article advisory paths."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PATH = _REPO_ROOT / "config" / "trusted_facts.json"


@lru_cache(maxsize=1)
def load_trusted_facts(path: Optional[str] = None) -> List[Dict[str, Any]]:
    p = Path(path) if path else _DEFAULT_PATH
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    facts = data.get("facts") if isinstance(data, dict) else data
    return list(facts or []) if isinstance(facts, list) else []


def lookup_trusted_facts(
    query: str,
    *,
    domain: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    limit: int = 2,
) -> List[Dict[str, Any]]:
    q = (query or "").lower()
    docs = {str(d).upper() for d in (document_ids or []) if d}
    hits: List[Dict[str, Any]] = []
    for fact in load_trusted_facts():
        if not isinstance(fact, dict):
            continue
        score = 0
        if domain and domain in (fact.get("domains") or []):
            score += 1
        for kw in fact.get("keywords") or []:
            if str(kw).lower() in q:
                score += 2
        for did in fact.get("document_ids") or []:
            if str(did).upper() in docs or any(str(did).upper() in d for d in docs):
                score += 3
        for ln in fact.get("law_numbers") or []:
            if str(ln).lower() in q:
                score += 2
        if score > 0:
            row = dict(fact)
            row["_score"] = score
            hits.append(row)
    hits.sort(key=lambda r: r.get("_score", 0), reverse=True)
    return hits[:limit]
