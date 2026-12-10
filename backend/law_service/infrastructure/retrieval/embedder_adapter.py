"""Embedding adapters implementing `EmbeddingPort` (HTTP Ollama/OpenAI-compatible & deterministic offline hash)."""
from __future__ import annotations

import hashlib
import math
import re
from typing import Optional

from law_service.domain import EmbeddingPort

_TOKEN_RE = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)


class DeterministicHashEmbedder(EmbeddingPort):
    """Zero-network bilingual token + char-trigram feature-hashing embedder (L2-normalized).

    Used for deterministic unit tests and offline environments without a live GPU embedding server.
    """

    def __init__(self, dimension: int = 128) -> None:
        if dimension < 16:
            raise ValueError("dimension must be >= 16")
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_query(self, text: str) -> list[float]:
        vec = [0.0] * self._dimension
        cleaned = (text or "").strip().lower()
        if not cleaned:
            return vec

        features: list[tuple[str, float]] = []
        for m in _TOKEN_RE.finditer(cleaned):
            tok = m.group(0)
            features.append((f"w:{tok}", 1.5))
            padded = f"<{tok}>"
            for i in range(max(0, len(padded) - 2)):
                features.append((f"g:{padded[i : i + 3]}", 0.5))

        for feat, weight in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self._dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[bucket] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 1e-12:
            vec = [v / norm for v in vec]
        return vec


class HttpEmbedderAdapter(EmbeddingPort):
    """HTTP embedding adapter supporting Ollama (`/api/embeddings`) and OpenAI (`/v1/embeddings`)."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        *,
        model: str = "bge-m3",
        openai_compatible: bool = False,
        api_key: Optional[str] = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._openai_compatible = openai_compatible
        self._api_key = api_key
        self._timeout = timeout_seconds

    def embed_query(self, text: str) -> list[float]:
        import httpx

        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        with httpx.Client(timeout=self._timeout) as client:
            if self._openai_compatible:
                endpoint = (
                    f"{self._base_url}/embeddings"
                    if self._base_url.endswith("/v1")
                    else f"{self._base_url}/v1/embeddings"
                )
                resp = client.post(
                    endpoint,
                    json={"model": self._model, "input": text},
                    headers=headers,
                )
                resp.raise_for_status()
                return [float(x) for x in resp.json()["data"][0]["embedding"]]

            resp = client.post(
                f"{self._base_url}/api/embeddings",
                json={"model": self._model, "prompt": text},
                headers=headers,
            )
            resp.raise_for_status()
            return [float(x) for x in resp.json()["embedding"]]
