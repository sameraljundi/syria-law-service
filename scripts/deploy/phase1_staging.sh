#!/usr/bin/env bash
# Phase 1 — local staging smoke (plan exit gate).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

echo "==> Starting stack (no reload override)..."
COMPOSE_FILE=docker-compose.yml docker compose up -d postgres qdrant orchestrator frontend

echo "==> Waiting for /health..."
for i in $(seq 1 30); do
  if curl -sf http://localhost:8010/health >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
curl -sf http://localhost:8010/health | python3 -m json.tool
echo "==> /ready"
curl -sf http://localhost:8010/ready | python3 -m json.tool

PY="${ROOT}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then PY=python3; fi

echo "==> Tier 0"
PYTHONPATH=backend "$PY" scripts/tmb_loop.py --tier 0

echo "==> Tier 1 (host URLs)"
QDRANT_URL=http://localhost:6333 OLLAMA_BASE_URL=http://localhost:11434 \
  PYTHONPATH=backend "$PY" scripts/tmb_loop.py --tier 1

echo "==> API query smoke (EN)"
curl -sf --max-time 120 -N -X POST http://localhost:8010/api/query \
  -H 'Content-Type: application/json' -H 'Accept: text/event-stream' \
  -d '{"text":"Is Investment Law 18 of 2021 still in force?","lang":"en","thread_id":"","user_id":"guest"}' \
  | head -5

echo ""
echo "Phase 1 core checks done. Optional: cd frontend && npx playwright test -g 'Multi-Turn Memory'"
