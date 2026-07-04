#!/usr/bin/env python3
"""
ingestion/retrieval_router.py
Multi-collection retrieval router for the Syrian Legal AI orchestrator.

Usage:
    from retrieval_router import retrieve_and_format
    results, context = retrieve_and_format(user_query, top_k=8)
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

# Allow importing shared routing from backend/tools when run from repo root.
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from tools.collection_router import (  # noqa: E402
    COLLECTION_GUIDES,
    COLLECTION_LEGAL,
    route_query,
)

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")

qdrant = QdrantClient(QDRANT_URL)


@dataclass
class SearchResult:
    score: float
    collection: str
    payload: dict
    point_id: str


def retrieve(
    query: str,
    *,
    top_k: int = 8,
    legal_filter: dict | None = None,
    score_threshold: float = 0.35,
    force_collections: list[str] | None = None,
) -> list[SearchResult]:
    from etl_pipeline import get_model

    vector = get_model().encode(query).tolist()
    collections = force_collections or route_query(query)
    results: list[SearchResult] = []

    for collection in collections:
        qdrant_filter = None
        if collection == COLLECTION_LEGAL and legal_filter:
            qdrant_filter = Filter(
                must=[
                    FieldCondition(key=k, match=MatchValue(value=v))
                    for k, v in legal_filter.items()
                ]
            )

        try:
            hits = qdrant.search(
                collection_name=collection,
                query_vector=vector,
                limit=top_k,
                query_filter=qdrant_filter,
                score_threshold=score_threshold,
            )
        except Exception as e:
            print(f"[ROUTER] Search failed for {collection}: {e}")
            continue

        for hit in hits:
            results.append(
                SearchResult(
                    score=hit.score,
                    collection=collection,
                    payload=hit.payload or {},
                    point_id=str(hit.id),
                )
            )

    results.sort(key=lambda r: r.score, reverse=True)
    return results[:top_k]


def format_context(results: list[SearchResult]) -> str:
    if not results:
        return "No relevant sources found."

    lines = []
    for i, r in enumerate(results, 1):
        p = r.payload

        if r.collection == COLLECTION_LEGAL:
            label = f"[LEGAL — {p.get('document_type', '?')}]"
            title = p.get("title_en") or p.get("title_ar") or p.get("document_id", "")
            article = p.get("article_number", "")
            ref = f"{title} — Article {article}" if article and article != "overview" else title
            text = p.get("text_arabic", "") or p.get("text_english", "")
        else:
            label = "[BUSINESS GUIDE]"
            ref = f"{p.get('title_en', '')} ({p.get('sector', '')})"
            text = p.get("text_english", "") or p.get("text_arabic", "")

        lines.append(f"[{i}] {label} {ref} (score: {r.score:.3f})\n{text[:1200]}")

    return "\n\n---\n\n".join(lines)


def retrieve_and_format(
    query: str,
    *,
    top_k: int = 8,
    legal_filter: dict | None = None,
    score_threshold: float = 0.35,
    force_collections: list[str] | None = None,
) -> tuple[list[SearchResult], str]:
    results = retrieve(
        query,
        top_k=top_k,
        legal_filter=legal_filter,
        score_threshold=score_threshold,
        force_collections=force_collections,
    )
    context = format_context(results)
    return results, context
