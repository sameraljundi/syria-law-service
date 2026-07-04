# backend/app/rag/reranker.py
"""Cross-encoder reranking (BAAI/bge-reranker-v2-m3) after vector retrieval."""

import os
import time

import torch
from sentence_transformers import CrossEncoder

_reranker: CrossEncoder | None = None


def get_reranker() -> CrossEncoder:
    global _reranker
    if _reranker is None:
        if torch.backends.mps.is_available():
            device = "mps"
        elif torch.cuda.is_available():
            device = "cuda"
        else:
            device = "cpu"
        model_name = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
        print(f">>> [RERANKER] Loading {model_name} on {device.upper()}...")
        _reranker = CrossEncoder(model_name, device=device)
    return _reranker


def chunk_text_for_rerank(payload: dict) -> str:
    """Score legal content only — no citation wrappers (cross-encoder noise)."""
    ar = (payload.get("text_arabic") or "").strip()
    en = (payload.get("text_english") or "").strip()
    title = payload.get("title_ar") or payload.get("title_en") or ""
    ref = payload.get("reference") or ""
    header = f"{title} {ref}".strip()
    body = ar if ar else en
    if header and body:
        return f"{header}\n{body}"
    return body or header or payload.get("document_id", "")


def rerank_hits(query: str, hits: list, top_k: int = 5) -> list:
    if not hits:
        return []
    if os.getenv("RAG_ENABLE_RERANK", "true").lower() in ("0", "false", "no"):
        return hits[:top_k]

    pairs = [(query, chunk_text_for_rerank(h.get("payload", {}))) for h in hits]
    start = time.monotonic()
    scores = get_reranker().predict(pairs)
    elapsed = time.monotonic() - start
    print(f">>> [RERANKER] Scored {len(pairs)} pair(s) in {elapsed:.1f}s")
    ranked = []
    for hit, score in zip(hits, scores):
        row = dict(hit)
        row["_rerank"] = float(score)
        ranked.append(row)
    ranked.sort(key=lambda h: h["_rerank"], reverse=True)
    return ranked[:top_k]
