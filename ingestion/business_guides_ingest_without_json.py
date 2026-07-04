#!/usr/bin/env python3
"""
ingestion/business_guides_ingest.py
Ingest investor/sector guide PDFs into a dedicated Qdrant collection: business_guides.
Run: python ingestion/business_guides_ingest.py
"""
from __future__ import annotations
import os, uuid
from pathlib import Path
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, FieldCondition, Filter, FilterSelector,
    MatchValue, PointStruct, VectorParams,
)
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from etl_pipeline import get_model, read_file, chunk_fixed_size

QDRANT_URL      = os.getenv("QDRANT_URL", "http://localhost:6333")
COLLECTION_NAME = "business_guides"
GUIDES_DIR      = "data/raw/investor Guide English"

qdrant = QdrantClient(QDRANT_URL)

GUIDES = [
    {"file": "banking-sector_en.pdf",           "doc_id": "SYR_GUIDE_BANKING",     "sector": "banking",     "domain": "financial",      "title_en": "Banking Sector Investment Guide"},
    {"file": "electricity-sector_en.pdf",        "doc_id": "SYR_GUIDE_ELECTRICITY", "sector": "energy",      "domain": "infrastructure", "title_en": "Electricity Sector Investment Guide"},
    {"file": "gas-sector_en.pdf",                "doc_id": "SYR_GUIDE_GAS",         "sector": "energy",      "domain": "infrastructure", "title_en": "Gas Sector Investment Guide"},
    {"file": "oil-sector_en.pdf",                "doc_id": "SYR_GUIDE_OIL",         "sector": "energy",      "domain": "infrastructure", "title_en": "Oil Sector Investment Guide"},
    {"file": "real-estate-sector_en.pdf",        "doc_id": "SYR_GUIDE_REAL_ESTATE", "sector": "real_estate", "domain": "property",       "title_en": "Real Estate Sector Investment Guide"},
    {"file": "telecom-technology-sector_en.pdf", "doc_id": "SYR_GUIDE_TELECOM",     "sector": "telecom",     "domain": "commercial",     "title_en": "Telecom & Technology Sector Investment Guide"},
    {"file": "the-investors-handbook_en.pdf",    "doc_id": "SYR_GUIDE_HANDBOOK",    "sector": "general",     "domain": "investment",     "title_en": "The Investor's Handbook"},
]


def ensure_collection() -> None:
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=1024, distance=Distance.COSINE),
        )
        print(f">>> Created collection: {COLLECTION_NAME}")
    else:
        print(f">>> Collection exists:  {COLLECTION_NAME}")


def _wipe_guide(doc_id: str) -> None:
    qdrant.delete(
        collection_name=COLLECTION_NAME,
        points_selector=FilterSelector(filter=Filter(must=[
            FieldCondition(key="doc_id", match=MatchValue(value=doc_id))
        ])),
    )


def ingest_guides(guides_dir: str = GUIDES_DIR) -> None:
    ensure_collection()
    model = get_model()
    total = 0

    for guide in GUIDES:
        filepath = os.path.join(guides_dir, guide["file"])
        if not os.path.isfile(filepath):
            print(f"  [SKIP] Not found: {filepath}")
            continue

        print(f"\n--- {guide['doc_id']} ---")
        text = read_file(filepath)
        if not text.strip():
            print(f"  [ERROR] Empty: {filepath}")
            continue

        chunks = chunk_fixed_size(text)
        print(f"  Chunks: {len(chunks)}")
        _wipe_guide(guide["doc_id"])

        points = []
        for chunk_id, content in chunks.items():
            embed = f"{guide['title_en']} | {guide['sector']}\n{content}"
            points.append(PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{guide['doc_id']}_{chunk_id}")),
                vector=model.encode(embed).tolist(),
                payload={
                    "document_type": "sector_guide",
                    "doc_id":        guide["doc_id"],
                    "title_en":      guide["title_en"],
                    "sector":        guide["sector"],
                    "domain":        guide["domain"],
                    "source_file":   guide["file"],
                    "chunk_id":      chunk_id,
                    "text_english":  content,
                    "text_arabic":   "",
                    "status":        "in_force",
                },
            ))

        for i in range(0, len(points), 128):
            qdrant.upsert(collection_name=COLLECTION_NAME, points=points[i:i+128])
        total += len(points)
        print(f"  [OK] {len(points)} points upserted.")

    print(f"\n>>> business_guides ingest complete. Total points: {total}")
    print(f">>> Collection points_count: {qdrant.get_collection(COLLECTION_NAME).points_count}")


if __name__ == "__main__":
    ingest_guides()
