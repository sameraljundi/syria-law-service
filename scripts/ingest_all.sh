#!/usr/bin/env bash
# scripts/ingest_all.sh
# Full ingest — run from project root inside Docker or locally.
# Usage: docker compose exec backend bash scripts/ingest_all.sh

set -e

echo "════════════════════════════════════════════"
echo "  Syrian Legal AI — Full Corpus Ingest"
echo "════════════════════════════════════════════"

echo ""
echo "▶ 1/5  Legislation master (1920-2025, 2305 docs)"
python ingestion/etl_pipeline.py \
  --manifest data/legislation_master.json \
  --incremental

echo ""
echo "▶ 2/5  Syrian Memory 2026 (80 decrees)"
python scripts/adapt_syrian_memory_2026.py
python ingestion/etl_pipeline.py \
  --manifest data/syrian_memory_2026.json \
  --incremental

echo ""
echo "▶ 3/5  Case law (Court of Cassation)"
python ingestion/etl_pipeline.py \
  --case-law \
  --case-law-manifest data/case_law_manifest.json

echo ""
echo "▶ 4/5  Business & sector guides (business_guides collection)"
python ingestion/business_guides_ingest.py

echo ""
echo "▶ 5/5  Verify both collections"
python3 -c "
from qdrant_client import QdrantClient
q = QdrantClient('http://localhost:6333')
for col in ['sovereign_legal_nodes', 'business_guides']:
    try:
        info = q.get_collection(col)
        print(f'  {col}: {info.points_count} points')
    except Exception as e:
        print(f'  {col}: ERROR - {e}')
"

echo ""
echo "Done."
