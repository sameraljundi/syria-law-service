"""Qdrant HTTP vector search adapter implementing `VectorSearchPort`."""
from __future__ import annotations

from datetime import date
from typing import Any, Optional, Sequence

from law_service.domain import CandidateArticleScore, VectorSearchPort


class QdrantVectorSearchAdapter(VectorSearchPort):
    """Dense vector search against Qdrant (`sovereign_legal_nodes`) with payload & temporal filtering."""

    def __init__(
        self,
        base_url: str = "http://localhost:6333",
        *,
        collection: str = "sovereign_legal_nodes",
        api_key: Optional[str] = None,
        timeout_seconds: float = 15.0,
        score_threshold: float = 0.35,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._collection = collection
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._score_threshold = score_threshold

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["api-key"] = self._api_key
        return headers

    def search_vectors(
        self,
        query_vector: Sequence[float],
        *,
        as_of_date: date,
        domains: tuple[str, ...] = (),
        entity_id: Optional[str] = None,
        include_inactive: bool = False,
        limit: int = 20,
    ) -> list[CandidateArticleScore]:
        import httpx

        must_filters: list[dict[str, Any]] = []
        if domains:
            must_filters.append({"key": "domain", "match": {"any": [d.lower() for d in domains]}})
        if entity_id:
            must_filters.append(
                {"key": "implementing_entities", "match": {"value": entity_id.strip().lower()}}
            )

        payload: dict[str, Any] = {
            "vector": [float(x) for x in query_vector],
            "limit": int(limit) * 2,
            "with_payload": True,
            "score_threshold": self._score_threshold,
        }
        if must_filters:
            payload["filter"] = {"must": must_filters}

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self._base_url}/collections/{self._collection}/points/search",
                json=payload,
                headers=self._headers(),
            )
            resp.raise_for_status()
            points = resp.json().get("result") or []

        as_of_iso = as_of_date.isoformat()
        candidates: list[CandidateArticleScore] = []
        for pt in points:
            pl = pt.get("payload") or {}
            law_id = pl.get("document_id") or pl.get("law_id")
            art_num = pl.get("article_number")
            if not law_id or not art_num:
                continue
            if str(pl.get("status", "")).lower() == "draft":
                continue

            if not include_inactive:
                eff_from = str(pl.get("effective_from") or pl.get("entry_into_force_date") or "")[:10]
                eff_to = str(pl.get("effective_to") or pl.get("end_of_application_date") or "")[:10]
                if eff_from and as_of_iso < eff_from:
                    continue
                if eff_to and as_of_iso >= eff_to:
                    continue

            candidates.append(
                CandidateArticleScore(
                    law_id=str(law_id),
                    article_number=str(art_num),
                    article_version=int(pl.get("version") or 1),
                    score=float(pt.get("score") or 0.0),
                )
            )
            if len(candidates) >= limit:
                break

        return candidates
