#!/usr/bin/env bash
# Phase 3 — sync Postgres catalog + Qdrant vectors to cloud (run from laptop with cloud env).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

: "${POSTGRES_URL:?Set POSTGRES_URL to Neon connection string}"
: "${QDRANT_URL:?Set QDRANT_URL to Qdrant Cloud cluster URL}"

PY="${ROOT}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then PY=python3; fi

echo "==> Orchestrator auth/session tables (required before migration 004)..."
POSTGRES_URL="$POSTGRES_URL" PYTHONPATH=backend "$PY" -c "from orchestrator.db import init_db; init_db(); print('init_db OK')"

echo "==> Apply migrations (001-005) via psql if not already done:"
echo "    psql \"\$POSTGRES_URL\" -f migrations/001_create_laws_table.sql"
echo "    ... through 005_laws_catalog_extend.sql"

echo "==> Sync laws catalog to Postgres..."
POSTGRES_URL="$POSTGRES_URL" LEGISLATION_MANIFEST="${LEGISLATION_MANIFEST:-data/legislation_master.json}" \
  PYTHONPATH=backend "$PY" ingestion/sync_laws_to_pg.py --incremental

echo "==> ETL vectors to Qdrant Cloud (uses OLLAMA_BASE_URL on this machine for embed)..."
: "${OLLAMA_BASE_URL:=http://localhost:11434}"
export QDRANT_URL QDRANT_API_KEY OLLAMA_BASE_URL
PYTHONPATH=backend "$PY" ingestion/etl_pipeline.py --incremental
PYTHONPATH=backend "$PY" ingestion/business_guides_ingest.py

echo "==> Verify remote readiness..."
curl -sf "${ORCHESTRATOR_URL:-http://localhost:8010}/ready" | python3 -m json.tool || true
echo "Cloud data sync complete."
