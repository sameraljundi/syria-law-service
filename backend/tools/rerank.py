"""Optional cross-encoder rerank — lazy-loaded, env-gated (no torch in slim orchestrator image)."""
from __future__ import annotations

import logging
import os
import time
from typing import List

logger = logging.getLogger(__name__)


def chunk_text_for_rerank(payload: dict) -> str:
    from tools.schema_config import runtime_fields

    fields = runtime_fields("rerank")
    parts: List[str] = []
    for field in fields:
        val = payload.get(field)
        if val:
            parts.append(str(val))
    if parts:
        return "\n".join(parts)
    ar = (payload.get("text_arabic") or "").strip()
    en = (payload.get("text_english") or "").strip()
    title = payload.get("title_ar") or payload.get("title_en") or ""
    ref = payload.get("reference") or ""
    header = f"{title} {ref}".strip()
    body = ar if ar else en
    if header and body:
        return f"{header}\n{body}"
    return body or header or str(payload.get("document_id", ""))


def rerank_hits(query: str, hits: list, top_k: int = 5) -> list:
    if not hits:
        return []
    if os.getenv("RAG_ENABLE_RERANK", "0").lower() in ("0", "false", "no"):
        return hits[:top_k]

    try:
        from sentence_transformers import CrossEncoder  # noqa: WPS433 — optional heavy dep
        import torch  # noqa: WPS433
    except ImportError:
        logger.warning("rerank skipped: sentence_transformers/torch not installed")
        return hits[:top_k]

    model_name = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
    if torch.backends.mps.is_available():
        device = "mps"
    elif torch.cuda.is_available():
        device = "cuda"
    else:
        device = "cpu"

    try:
        model = CrossEncoder(model_name, device=device)
        pairs = [(query, chunk_text_for_rerank(h.get("payload", {}))) for h in hits]
        start = time.monotonic()
        scores = model.predict(pairs)
        elapsed = time.monotonic() - start
        logger.info("rerank scored %d pairs in %.1fs", len(pairs), elapsed)
        ranked = []
        for hit, score in zip(hits, scores):
            row = dict(hit)
            row["_rerank"] = float(score)
            ranked.append(row)
        ranked.sort(key=lambda h: h["_rerank"], reverse=True)
        return ranked[:top_k]
    except Exception as e:
        logger.warning("rerank failed, using vector order: %s", e)
        return hits[:top_k]
