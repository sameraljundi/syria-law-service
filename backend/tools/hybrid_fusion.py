"""Pure hybrid fusion helpers (no I/O) — safe for offline eval and unit tests."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

RRF_K = int(os.getenv("HYBRID_RRF_K", "60"))
HYBRID_FUSION = os.getenv("HYBRID_FUSION", "rrf").lower()
LEXICAL_SPARSE_MIN = int(os.getenv("HYBRID_LEXICAL_SPARSE_MIN", "3"))
SEMANTIC_DENSE_MIN = int(os.getenv("HYBRID_SEMANTIC_DENSE_MIN", "5"))
WEIGHTED_ALPHA = float(os.getenv("HYBRID_WEIGHTED_ALPHA", "0.5"))

RetrievalProfile = str  # lexical_heavy | semantic_heavy | balanced


def _hit_key(hit: Dict) -> str:
    pl = hit.get("payload") or {}
    doc_id = pl.get("document_id") or pl.get("doc_id")
    if doc_id:
        return str(doc_id)
    art = pl.get("article_number")
    if art:
        return f"{doc_id or 'na'}:{art}"
    return str(hit.get("id", id(hit)))


def classify_retrieval_profile(dense_count: int, sparse_count: int) -> RetrievalProfile:
    """Classify query retrieval skew from hybrid leg counts."""
    if sparse_count >= LEXICAL_SPARSE_MIN and dense_count < SEMANTIC_DENSE_MIN:
        return "lexical_heavy"
    if dense_count >= SEMANTIC_DENSE_MIN and sparse_count < LEXICAL_SPARSE_MIN:
        return "semantic_heavy"
    return "balanced"


def weighted_fusion(dense: List[Dict], sparse: List[Dict], *, alpha: float = WEIGHTED_ALPHA) -> List[Dict]:
    """Normalized score blend (alternative to RRF for A/B tuning)."""
    by_key: Dict[str, Dict] = {}
    scores: Dict[str, float] = {}

    def _add(hits: List[Dict], weight: float) -> None:
        if not hits:
            return
        raw = [float(h.get("score", 0)) for h in hits if isinstance(h, dict)]
        max_s = max(raw) if raw else 1.0
        for hit in hits:
            if not isinstance(hit, dict) or hit.get("error"):
                continue
            key = _hit_key(hit)
            norm = float(hit.get("score", 0)) / max_s if max_s else 0.0
            scores[key] = scores.get(key, 0.0) + weight * norm
            by_key[key] = hit

    _add(dense, alpha)
    _add(sparse, 1.0 - alpha)
    ordered = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)
    fused: List[Dict] = []
    for key in ordered:
        row = dict(by_key[key])
        row["score"] = scores[key]
        row["_weighted_score"] = scores[key]
        fused.append(row)
    return fused


def reciprocal_rank_fusion(
    ranklists: List[List[Dict]],
    *,
    k: int = RRF_K,
    leg_weights: Optional[List[float]] = None,
) -> List[Dict]:
    scores: Dict[str, float] = {}
    hit_by_key: Dict[str, Dict] = {}
    for leg_idx, ranklist in enumerate(ranklists):
        weight = 1.0
        if leg_weights and leg_idx < len(leg_weights):
            weight = float(leg_weights[leg_idx])
        for rank, hit in enumerate(ranklist, start=1):
            if not isinstance(hit, dict) or hit.get("error"):
                continue
            key = _hit_key(hit)
            scores[key] = scores.get(key, 0.0) + weight / (k + rank)
            hit_by_key[key] = hit
    ordered = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
    fused: List[Dict] = []
    for key in ordered:
        row = dict(hit_by_key[key])
        row["score"] = scores[key]
        row["_rrf_score"] = scores[key]
        fused.append(row)
    return fused


def fuse_ranklists(
    dense: List[Dict],
    sparse: List[Dict],
    *,
    k: int = RRF_K,
    dense_weight: float = 0.5,
    sparse_weight: float = 0.5,
) -> List[Dict]:
    """Fuse dense and sparse lists using configured strategy and per-leg weights."""
    if not dense and not sparse:
        return []
    if not sparse:
        return dense
    if not dense:
        return sparse
    total = float(dense_weight) + float(sparse_weight)
    if total <= 0:
        dw, sw = 0.5, 0.5
    else:
        dw, sw = float(dense_weight) / total, float(sparse_weight) / total
    if HYBRID_FUSION == "weighted":
        return weighted_fusion(dense, sparse, alpha=dw)
    return reciprocal_rank_fusion([dense, sparse], k=k, leg_weights=[dw, sw])


def apply_boost_fields(
    query: str,
    hits: List[Dict],
    boost_fields: List[str],
    *,
    boost_per_match: float = 0.05,
) -> List[Dict]:
    """Post-fusion score bump when query tokens overlap profile boost_fields in payload."""
    if not boost_fields or not hits:
        return hits
    tokens = {t.lower() for t in re.findall(r"\w+", query or "") if len(t) > 1}
    if not tokens:
        return hits
    boosted: List[Dict] = []
    for hit in hits:
        pl = hit.get("payload") or {}
        bonus = 0.0
        for field in boost_fields:
            val = pl.get(field)
            if val is None:
                continue
            text = " ".join(str(v) for v in val) if isinstance(val, list) else str(val)
            field_tokens = {t.lower() for t in re.findall(r"\w+", text) if len(t) > 1}
            overlap = len(tokens & field_tokens)
            if overlap:
                bonus += boost_per_match * overlap
        if bonus:
            hit = dict(hit)
            hit["score"] = float(hit.get("score", 0)) + bonus
            hit["_boost_bonus"] = bonus
        boosted.append(hit)
    boosted.sort(key=lambda h: h.get("score", 0), reverse=True)
    return boosted


_PAYLOAD_ENUM_BOOSTS: Dict[str, Dict[str, float]] = {
    "in_force": 0.03,
    "amended": 0.02,
    "active": 0.03,
    "repealed": -0.05,
}


def apply_payload_boosts(
    hits: List[Dict],
    fields: List[str],
    *,
    enum_boosts: Optional[Dict[str, float]] = None,
) -> List[Dict]:
    """Score bump/penalty for enum payload fields (e.g. status, instrument_type)."""
    if not fields or not hits:
        return hits
    boosts = enum_boosts or _PAYLOAD_ENUM_BOOSTS
    adjusted: List[Dict] = []
    for hit in hits:
        pl = hit.get("payload") or {}
        bonus = 0.0
        for field in fields:
            val = pl.get(field)
            if val is None:
                continue
            key = str(val).lower().strip()
            bonus += boosts.get(key, 0.0)
        if bonus:
            hit = dict(hit)
            hit["score"] = float(hit.get("score", 0)) + bonus
            hit["_payload_boost"] = bonus
        adjusted.append(hit)
    adjusted.sort(key=lambda h: h.get("score", 0), reverse=True)
    return adjusted
