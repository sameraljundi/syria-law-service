#!/usr/bin/env bash
# Phase 2 — prod Docker image against local Postgres/Qdrant (plan exit gate).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

IMAGE="${STAGING_IMAGE:-syrian-legal-orchestrator:staging}"
NETWORK="${DOCKER_NETWORK:-syrian-legal-ai_sovereign_net}"

echo "==> Building prod image..."
docker build -f Dockerfile.orchestrator -t "$IMAGE" .

echo "==> Ensuring postgres + qdrant up..."
COMPOSE_FILE=docker-compose.yml docker compose up -d postgres qdrant
docker compose stop orchestrator 2>/dev/null || true

echo "==> Running staging container on :8010..."
docker rm -f orchestrator-staging 2>/dev/null || true
docker run -d --name orchestrator-staging -p 8010:8010 \
  --network "$NETWORK" \
  -e POSTGRES_URL="${POSTGRES_URL:-postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db}" \
  -e QDRANT_URL="${QDRANT_URL:-http://qdrant:6333}" \
  -e OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-http://host.docker.internal:11434}" \
  -e LLM_MODEL="${LLM_MODEL:-qwen2.5:7b}" \
  -e ENABLE_PG_LAW_LOOKUP=1 \
  -e ENABLE_USER_MEMORY=1 \
  -e SESSION_SECRET="${SESSION_SECRET:-staging-local-secret}" \
  -e CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:4173}" \
  "$IMAGE"

sleep 5
curl -sf http://localhost:8010/health | python3 -m json.tool
curl -sf http://localhost:8010/ready | python3 -m json.tool

echo "==> SSE smoke"
curl -sf --max-time 90 -N -X POST http://localhost:8010/api/query \
  -H 'Content-Type: application/json' -H 'Accept: text/event-stream' \
  -d '{"text":"What is Decree 35 of 2005 about?","lang":"en","thread_id":"","user_id":"guest"}' \
  | head -3

echo ""
echo "Phase 2 container staging OK. Stop with: docker rm -f orchestrator-staging"
