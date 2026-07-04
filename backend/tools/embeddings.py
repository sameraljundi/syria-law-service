"""Shared embedding client — Ollama native or OpenAI-compatible (EMBEDDING_BASE_URL)."""
from __future__ import annotations

import os
from typing import List

import httpx

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "bge-m3")
EMBED_TIMEOUT = float(os.getenv("RAG_EMBED_TIMEOUT", "90"))
OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434").rstrip("/")
# Optional OpenAI-compatible endpoint (Together, Jina, etc.) — Phase 4 cloud embed
EMBEDDING_BASE = (os.getenv("EMBEDDING_BASE_URL") or "").rstrip("/")


def embed_text(text: str) -> List[float]:
    """Return embedding vector for text using configured backend."""
    if EMBEDDING_BASE:
        return _embed_openai_compatible(text)
    return _embed_ollama(text)


def _embed_ollama(text: str) -> List[float]:
    with httpx.Client(timeout=EMBED_TIMEOUT) as client:
        r = client.post(
            f"{OLLAMA_BASE}/api/embeddings",
            json={"model": EMBEDDING_MODEL, "prompt": text},
        )
        r.raise_for_status()
        return r.json()["embedding"]


def _embed_openai_compatible(text: str) -> List[float]:
    base = EMBEDDING_BASE if EMBEDDING_BASE.endswith("/v1") else f"{EMBEDDING_BASE}/v1"
    with httpx.Client(timeout=EMBED_TIMEOUT) as client:
        r = client.post(
            f"{base}/embeddings",
            json={"model": EMBEDDING_MODEL, "input": text},
        )
        r.raise_for_status()
        data = r.json()["data"]
        if not data:
            raise ValueError("empty embedding response")
        return data[0]["embedding"]


def check_embed_ready() -> dict:
    """Probe embed backend for /ready health."""
    try:
        embed_text("ready")
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}
