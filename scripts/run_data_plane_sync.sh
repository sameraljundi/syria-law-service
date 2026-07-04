#!/usr/bin/env bash
# Run after translation: incremental Qdrant ETL + Postgres law catalog sync.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "==> ETL (incremental Qdrant)"
python3 ingestion/etl_pipeline.py --incremental

echo "==> Postgres sync (incremental)"
python3 ingestion/sync_laws_to_pg.py --incremental

echo "==> Verify row counts"
POSTGRES_URL="${POSTGRES_URL:-postgresql://postgres:securepassword123@localhost:5432/sovereign_legal_db}" \
  python3 scripts/verify_pg_sync.py

echo "==> Validate expect_retrieval_id cases (optional)"
python3 scripts/validate_retrieval_ids.py || true

echo "Done. Set ENABLE_PG_LAW_LOOKUP=1 in orchestrator env for hybrid FTS."
