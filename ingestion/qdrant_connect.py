"""Qdrant client helper — local Docker or Qdrant Cloud (QDRANT_API_KEY)."""
from __future__ import annotations

import os

from qdrant_client import QdrantClient


def qdrant_url() -> str:
    return os.getenv("QDRANT_URL", "http://localhost:6333").rstrip("/")


def qdrant_api_key() -> str | None:
    key = (os.getenv("QDRANT_API_KEY") or "").strip()
    return key or None


def get_qdrant_client() -> QdrantClient:
    url = qdrant_url()
    api_key = qdrant_api_key()
    if api_key:
        return QdrantClient(url=url, api_key=api_key)
    return QdrantClient(url=url)


def qdrant_http_headers() -> dict[str, str]:
    key = qdrant_api_key()
    return {"api-key": key} if key else {}
