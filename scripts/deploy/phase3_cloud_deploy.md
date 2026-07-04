# Phase 3 — cloud demo deploy (manual steps)

Prerequisites: Phase 1–2 passed locally. Copy `.env.staging.example` → `.env.staging` (gitignored).

## 0. Credentials

```bash
cp .env.staging.example .env.staging
# Set POSTGRES_URL, QDRANT_URL, QDRANT_API_KEY
set -a && source .env.staging && set +a
```

**Rotate Neon password and Qdrant API key** if they were ever pasted in chat.

## 1. Neon Postgres

```bash
bash scripts/deploy/apply_neon_migrations.sh
PYTHONPATH=backend python3 ingestion/sync_laws_to_pg.py
```

Verify: `psql "$POSTGRES_URL" -t -c "SELECT count(*) FROM laws;"` → ~2395 rows.

## 2. Qdrant Cloud

Upload vectors via Docker (CPU BGE-M3; allow several hours for ~758+ changed laws):

```bash
COMPOSE_PROFILES=ingest docker compose run --rm --no-deps \
  -e QDRANT_URL="$QDRANT_URL" -e QDRANT_API_KEY="$QDRANT_API_KEY" \
  ingestion python /app/ingestion/etl_pipeline.py --incremental

COMPOSE_PROFILES=ingest docker compose run --rm --no-deps \
  -e QDRANT_URL="$QDRANT_URL" -e QDRANT_API_KEY="$QDRANT_API_KEY" \
  ingestion python /app/ingestion/business_guides_ingest.py
```

Verify point counts:

```bash
PYTHONPATH=ingestion python3 -c "
from qdrant_connect import get_qdrant_client
c = get_qdrant_client()
for name in ('sovereign_legal_nodes','business_guides'):
    print(name, c.get_collection(name).points_count)
"
```

## 3. Render (API)

1. Connect repo → Web Service → Docker (`render.yaml` + `Dockerfile.orchestrator`).
2. Set env from `.env.staging` plus:
   - `LLM_BASE_URL=https://api.groq.com/openai/v1` (or other host)
   - `LLM_MODEL=<groq-model>`
   - `CORS_ORIGINS=https://your-app.vercel.app`
   - `OLLAMA_BASE_URL` → tunnel or embed VM for query embeddings (Phase 3 staging)

## 4. Vercel (frontend)

- Root: `frontend/`
- `VITE_PUBLIC_API_URL=https://your-service.onrender.com`

## 5. Smoke

```bash
python3 scripts/deploy/cloud_smoke.py --api "$ORCHESTRATOR_URL" --multiturn
```

Phase 4: [`phase4_auth_setup.md`](../operations/phase4_auth_setup.md) and `phase4_ga_checklist.sh`.
