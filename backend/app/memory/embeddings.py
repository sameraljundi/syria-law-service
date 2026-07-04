# backend/app/memory/embeddings.py
"""
Shared BGE-M3 embedding singleton.

BGE-M3 is loaded once and reused for both RAG and long-term memory, avoiding
multiple copies of the ~2 GB model in memory.
"""

import torch
from sentence_transformers import SentenceTransformer

_model = None


def get_embedder() -> SentenceTransformer:
    global _model
    if _model is None:
        if torch.backends.mps.is_available():
            device = "mps"
        elif torch.cuda.is_available():
            device = "cuda"
        else:
            device = "cpu"
        print(f">>> [EMBEDDINGS] Loading BGE-M3 on {device.upper()}...")
        _model = SentenceTransformer("BAAI/bge-m3", device=device)
    return _model


def embed(text: str) -> list[float]:
    return get_embedder().encode(text).tolist()
