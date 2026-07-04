#!/usr/bin/env python3
"""
ingestion/business_guides_ingest.py
Manifest-driven ingest for official/business guides into Qdrant.

Run from anywhere:
  python ingestion/business_guides_ingest.py
  python ../ingestion/business_guides_ingest.py   # if cwd is data/
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "backend"))

from etl_pipeline import chunk_fixed_size, get_model, read_file  # noqa: E402
from qdrant_connect import get_qdrant_client, qdrant_url  # noqa: E402
from schema_config import build_guide_embed_text, build_guide_payload  # noqa: E402

QDRANT_URL = qdrant_url()
COLLECTION_NAME = "business_guides"
GUIDES_DIR = str(ROOT / "data" / "raw" / "investor Guide English")
MANIFEST_PATH = str(ROOT / "data" / "business_guides_master.json")

qdrant = get_qdrant_client()


def load_manifest(path: str = MANIFEST_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def reset_collection() -> None:
    if qdrant.collection_exists(COLLECTION_NAME):
        qdrant.delete_collection(collection_name=COLLECTION_NAME)
        print(f">>> Deleted collection: {COLLECTION_NAME}")

    qdrant.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=VectorParams(size=1024, distance=Distance.COSINE),
    )
    print(f">>> Created collection: {COLLECTION_NAME}")


def _get_source_path(guide: dict, guides_dir: str) -> str:
    return os.path.join(guides_dir, guide["source_file"])


def ingest_guides(guides_dir: str = GUIDES_DIR, manifest_path: str = MANIFEST_PATH) -> None:
    reset_collection()
    manifest = load_manifest(manifest_path)
    model = get_model()
    total = 0

    for guide in manifest.get("documents", []):
        doc_id = guide["doc_id"]
        filepath = _get_source_path(guide, guides_dir)

        if not os.path.isfile(filepath):
            print(f"  [SKIP] Not found: {filepath}")
            continue

        print(f"\n--- {doc_id} ---")
        text = read_file(filepath)
        if not text.strip():
            print(f"  [ERROR] Empty: {filepath}")
            continue

        chunks = chunk_fixed_size(text)
        print(f"  Chunks: {len(chunks)}")

        section_meta = guide.get("sections", [])
        points = []

        for chunk_id, content in chunks.items():
            section = next((s for s in section_meta if s.get("chunk_id") == chunk_id), None)
            embed_text = build_guide_embed_text(guide, body_text=content, section=section)
            payload = build_guide_payload(
                guide,
                chunk_id=chunk_id,
                body_text=content,
                section=section,
                extra={
                    "validity": guide.get("validity", "Guide Effective"),
                    "scope": guide.get("scope", "National"),
                    "source_file": guide["source_file"],
                    "source_language": guide.get("source_language", "en"),
                    "language_coverage": guide.get("language_coverage", "en_ar"),
                },
            )
            points.append(
                PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{doc_id}_{chunk_id}")),
                    vector=model.encode(embed_text).tolist(),
                    payload=payload,
                )
            )

        if points:
            qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
            total += len(points)
            print(f"  [OK] {len(points)} points upserted.")

    print(f"\n>>> business_guides ingest complete. Total points: {total}")
    print(f">>> Collection points_count: {qdrant.get_collection(COLLECTION_NAME).points_count}")


if __name__ == "__main__":
    ingest_guides()
