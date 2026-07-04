"""Qdrant HTTP headers / URL for orchestrator tools (local or Qdrant Cloud)."""
from __future__ import annotations

import os


def qdrant_url() -> str:
    return os.getenv("QDRANT_URL", "http://qdrant:6333").strip().rstrip("/")


def qdrant_http_headers() -> dict[str, str]:
    key = (os.getenv("QDRANT_API_KEY") or "").strip()
    return {"api-key": key} if key else {}
