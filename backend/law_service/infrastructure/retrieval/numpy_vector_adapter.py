"""In-memory / `.npz` NumPy dense vector search adapter with strict `as_of_date` pre-filtering."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from law_service.domain import (
    ArticleStatus,
    ArticleVersion,
    CandidateArticleScore,
    EmbeddingPort,
    Law,
    LawStatus,
    VectorSearchPort,
)


@dataclass(frozen=True)
class VectorMetadataEntry:
    """Temporal and scope metadata aligned row-for-row with the L2-normalized embedding matrix."""

    law_id: str
    article_number: str
    article_version: int
    effective_from: date
    effective_to: Optional[date]
    law_effective_from: date
    law_effective_to: Optional[date]
    domains: tuple[str, ...]
    implementing_entities: tuple[str, ...]
    is_draft: bool


def _l2_normalize_vector(vec: Sequence[float]) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm > 1e-12:
        arr = arr / norm
    return arr


class NumpyVectorSearchAdapter(VectorSearchPort):
    """Exact SIMD cosine search over an L2-normalized `float32` matrix (powers tests & offline snapshots)."""

    def __init__(self, dimension: int = 128) -> None:
        self._dimension = dimension
        self._entries: list[VectorMetadataEntry] = []
        self._rows: list[np.ndarray] = []
        self._key_to_idx: dict[tuple[str, str, int], int] = {}

    @property
    def size(self) -> int:
        return len(self._entries)

    @property
    def dimension(self) -> int:
        return self._dimension

    def index_law(self, law: Law, embedder: EmbeddingPort) -> None:
        """Index or refresh every `ArticleVersion` on `law` using `embedder`."""
        law_is_draft = law.status == LawStatus.DRAFT
        for art in law.all_article_versions():
            composite_text = " ".join(
                part
                for part in (
                    law.title_ar,
                    law.title_en or "",
                    art.title_ar or "",
                    art.title_en or "",
                    art.text_ar,
                    art.text_en or "",
                )
                if part
            )
            vec = embedder.embed_query(composite_text)
            self.upsert_article_vector(law=law, article=art, vector=vec, force_draft=law_is_draft)

    def upsert_article_vector(
        self,
        *,
        law: Law,
        article: ArticleVersion,
        vector: Sequence[float],
        force_draft: bool = False,
    ) -> None:
        norm_vec = _l2_normalize_vector(vector)
        if not self._rows:
            self._dimension = int(norm_vec.shape[0])
        elif norm_vec.shape[0] != self._dimension:
            raise ValueError(
                f"Vector dimension mismatch: expected {self._dimension}, got {norm_vec.shape[0]}"
            )

        entry = VectorMetadataEntry(
            law_id=law.id.value,
            article_number=article.article_number,
            article_version=article.version,
            effective_from=article.effective_range.effective_from,
            effective_to=article.effective_range.effective_to,
            law_effective_from=law.effective_range.effective_from,
            law_effective_to=law.effective_range.effective_to,
            domains=law.domains,
            implementing_entities=law.implementing_entities,
            is_draft=force_draft or law.status == LawStatus.DRAFT or article.status == ArticleStatus.DRAFT,
        )
        key = (entry.law_id, entry.article_number, entry.article_version)
        if key in self._key_to_idx:
            idx = self._key_to_idx[key]
            self._entries[idx] = entry
            self._rows[idx] = norm_vec
        else:
            idx = len(self._entries)
            self._key_to_idx[key] = idx
            self._entries.append(entry)
            self._rows.append(norm_vec)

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
        if not self._entries:
            return []

        q_vec = _l2_normalize_vector(query_vector)
        if q_vec.shape[0] != self._dimension:
            return []

        domain_set = {d.strip().lower() for d in domains if d and d.strip()}
        norm_entity = entity_id.strip().lower() if entity_id else None

        eligible_indices: list[int] = []
        for idx, e in enumerate(self._entries):
            if e.is_draft:
                continue
            if not include_inactive:
                if as_of_date < e.effective_from:
                    continue
                if e.effective_to is not None and as_of_date >= e.effective_to:
                    continue
                if as_of_date < e.law_effective_from:
                    continue
                if e.law_effective_to is not None and as_of_date >= e.law_effective_to:
                    continue
            if domain_set and not (set(e.domains) & domain_set):
                continue
            if norm_entity and norm_entity not in e.implementing_entities:
                continue
            eligible_indices.append(idx)

        if not eligible_indices:
            return []

        sub_matrix = np.vstack([self._rows[i] for i in eligible_indices])
        scores = sub_matrix @ q_vec
        ranked_local = np.argsort(-scores)[: int(limit)]

        out: list[CandidateArticleScore] = []
        for local_pos in ranked_local:
            score = float(scores[int(local_pos)])
            if score <= 0.0:
                continue
            entry = self._entries[eligible_indices[int(local_pos)]]
            out.append(
                CandidateArticleScore(
                    law_id=entry.law_id,
                    article_number=entry.article_number,
                    article_version=entry.article_version,
                    score=score,
                )
            )
        return out

    def save_npz(self, path: str | Path) -> None:
        """Export deterministic `.npz` vector bundle for signed air-gapped snapshot releases."""
        if self._rows:
            matrix = np.vstack(self._rows).astype(np.float32)
        else:
            matrix = np.zeros((0, self._dimension), dtype=np.float32)

        meta_records = [
            {
                "law_id": e.law_id,
                "article_number": e.article_number,
                "article_version": e.article_version,
                "effective_from": e.effective_from.isoformat(),
                "effective_to": e.effective_to.isoformat() if e.effective_to else None,
                "law_effective_from": e.law_effective_from.isoformat(),
                "law_effective_to": e.law_effective_to.isoformat() if e.law_effective_to else None,
                "domains": list(e.domains),
                "implementing_entities": list(e.implementing_entities),
                "is_draft": e.is_draft,
            }
            for e in self._entries
        ]
        meta_bytes = json.dumps(
            {"dimension": self._dimension, "entries": meta_records},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        meta_arr = np.frombuffer(meta_bytes, dtype=np.uint8)
        np.savez_compressed(str(path), vectors=matrix, metadata=meta_arr)

    @classmethod
    def load_npz(cls, path: str | Path) -> "NumpyVectorSearchAdapter":
        """Load an offline `.npz` vector bundle without `allow_pickle` (safe deserialization)."""
        with np.load(str(path), allow_pickle=False) as archive:
            matrix = archive["vectors"].astype(np.float32)
            meta_bytes = archive["metadata"].tobytes()

        meta = json.loads(meta_bytes.decode("utf-8"))
        adapter = cls(dimension=int(meta["dimension"]))
        for idx, rec in enumerate(meta["entries"]):
            entry = VectorMetadataEntry(
                law_id=str(rec["law_id"]),
                article_number=str(rec["article_number"]),
                article_version=int(rec["article_version"]),
                effective_from=date.fromisoformat(rec["effective_from"]),
                effective_to=date.fromisoformat(rec["effective_to"]) if rec["effective_to"] else None,
                law_effective_from=date.fromisoformat(rec["law_effective_from"]),
                law_effective_to=date.fromisoformat(rec["law_effective_to"])
                if rec["law_effective_to"]
                else None,
                domains=tuple(rec["domains"]),
                implementing_entities=tuple(rec["implementing_entities"]),
                is_draft=bool(rec["is_draft"]),
            )
            key = (entry.law_id, entry.article_number, entry.article_version)
            adapter._key_to_idx[key] = idx
            adapter._entries.append(entry)
            adapter._rows.append(matrix[idx])
        return adapter
