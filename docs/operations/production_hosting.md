# Production hosting (GitHub, containers, free/low-cost)

Ship a clean repo, containerized orchestrator, and managed data services without committing secrets, raw PDFs, or local debug artifacts.

## Target topology

```text
Browser → Vercel (SvelteKit) → Render/Fly (orchestrator :8010)
                                    ├→ Managed Postgres (laws, sessions)
                                    ├→ Qdrant Cloud (vectors)
                                    └→ Hosted LLM / embeddings API
```

| Piece | Free / low-cost option | Notes |
|-------|------------------------|--------|
| Frontend | **Vercel** | `frontend/`; set `VITE_PUBLIC_API_URL` |
| API | **Render** Docker or **Fly.io** | `backend/Dockerfile.orchestrator`; health `/health` |
| Postgres | Neon, Supabase, or Render Postgres | Run migrations `001`–`005` once |
| Qdrant | [Qdrant Cloud](https://cloud.qdrant.io) free tier | Load vectors via one-off ETL from laptop/CI |
| LLM / embeddings | Groq, OpenRouter, Together, etc. | **Not** local Ollama on free PaaS |
| Secrets | Platform env UI + GitHub Actions secrets | Never commit `.env` |

**Cost reality:** A demo can stay near-free (Vercel + Render free web + Neon + Qdrant free + cheap LLM). Sustained traffic and the full ~33k-vector corpus may need paid Qdrant/LLM. Render free **spins down** (cold start on first request).

## Phased deploy (local → container → cloud → GA)

Run in order; scripts live in [`scripts/deploy/`](../../scripts/deploy/):

| Phase | Script | Purpose |
|-------|--------|---------|
| 1 | `phase1_staging.sh` | Local stack, Tier 0/1, API smoke |
| 2 | `phase2_container_staging.sh` | Prod `Dockerfile.orchestrator` image vs local PG/Qdrant |
| 2b | `cd frontend && VITE_PUBLIC_API_URL=... npm run build && npm run preview` | Prod frontend bundle |
| 3 | `sync_cloud_data.sh` + Render/Vercel deploy | Neon + Qdrant Cloud sync; see `render.yaml` |
| 3/4 smoke | `cloud_smoke.py --api $ORCHESTRATOR_URL [--multiturn]` | Health, EN/AR, optional mem_t |
| 4 GA | `phase4_ga_checklist.sh` | Post-go-live checklist |

Copy [`.env.staging.example`](../../.env.staging.example) → `.env.staging` (gitignored). Set `CORS_ORIGINS` and `EMBEDDING_BASE_URL` before cloud deploy. Google OAuth: [`phase4_auth_setup.md`](phase4_auth_setup.md).

## GitHub repo hygiene

### Do not push

| Path / pattern | Why |
|----------------|-----|
| `.env`, credentials | Secrets |
| `data/raw/**` (PDFs) | Large; often non-redistributable |
| `data/_archive/`, `*.bak`, `*.pre_cjk_sanitize.bak` | Local backups |
| `.cursor/debug-*.log` | Local debug |
| `test_results.json` | Ephemeral, large |
| `.venv/`, `node_modules/` | Reproducible from lockfiles |

### Manifests

Keep sanitized `data/legislation_master.json` and `data/business_guides_master.json` in the repo for demos, **or** publish as a GitHub Release / object storage and download at deploy if size limits apply.

### Local setup

```bash
git clone <repo>
cp .env.example .env   # fill secrets
docker compose -f docker-compose.yml -f docker-compose.override.yml up postgres qdrant orchestrator frontend
```

See also root `README.md`.

## Containers

| Image | Dockerfile | Role |
|-------|------------|------|
| Orchestrator | `backend/Dockerfile.orchestrator` | Only public API (`:8010`) |
| Frontend | Prefer **Vercel** (no container); optional `frontend/Dockerfile` | UI |
| Ingest | Compose profile `ingest` / one-off job | Not a 24/7 free web service |

**Compose profiles:**

- **dev:** postgres + qdrant + orchestrator + frontend (Ollama on host via `host.docker.internal`)
- **prod-like:** orchestrator only; external `POSTGRES_URL`, `QDRANT_URL`, `LLM_BASE_URL` / `OLLAMA_BASE_URL`

**Image contents:** orchestrator image copies `orchestrator/`, `tools/`, `main_orchestrator.py`. For production, also bake or mount `config/` and minimal manifests (`legislation_master.json` for alias_resolver), or download manifests at startup. Do **not** bake `data/raw` PDFs.

**Health:** `/health` (liveness), `/ready` (deps). Free tiers often only support one path — use `/health`.

## Deploy playbook

### 1. Frontend (Vercel)

- Project root: `frontend/`
- Framework: SvelteKit (`frontend/vercel.json`)
- Env: `VITE_PUBLIC_API_URL=https://<your-api-host>`
- Allow the Vercel origin in orchestrator CORS if restricted

### 2. API (Render free Docker)

- Dockerfile: `backend/Dockerfile.orchestrator`
- Context: `backend/` (extend Dockerfile to `COPY` `../config` and manifests if build context is monorepo — or use a root Dockerfile that copies `backend/` + `config/` + `data/*.json`)
- Env (set in Render UI; see `.env.example`):
  - `POSTGRES_URL`, `QDRANT_URL`, `QDRANT_API_KEY`
  - `LLM_BASE_URL`, `LLM_MODEL` (or `OLLAMA_BASE_URL` if compatible)
  - `ENABLE_PG_LAW_LOOKUP=1`, `ENABLE_USER_MEMORY=1`
  - `SESSION_SECRET`, `GOOGLE_CLIENT_ID` (if auth)
- `render.yaml` is aligned with the orchestrator image

**Alternative:** Fly.io shared-cpu if you need fewer cold starts than Render free.

### 3. Postgres

- Create DB; apply `migrations/001_*.sql` … `005_*.sql`
- Run `python3 ingestion/sync_laws_to_pg.py --incremental` from a machine that can reach the DB (laptop or CI), with `LEGISLATION_MANIFEST` pointing at the sanitized manifest

### 4. Qdrant Cloud

- Create cluster; set `QDRANT_URL` + API key on the API service
- Load vectors from a laptop/CI (not on free Render disk):

```bash
export QDRANT_URL=https://...
export QDRANT_API_KEY=...
python3 ingestion/etl_pipeline.py --incremental
python3 ingestion/business_guides_ingest.py
```

### 5. LLM / embeddings

- Point `LLM_BASE_URL` at an OpenAI-compatible endpoint (Groq, OpenRouter, etc.)
- Embeddings: same provider or a small hosted BGE-compatible service; orchestrator expects an embeddings path compatible with current `rag_search` / Ollama-style clients — adapt env if using a different API shape

### 6. Optional GitHub Actions deploy

- On push to `main`: build/push image to GHCR → deploy to Render/Fly
- Store all secrets in Actions / platform UI
- Do **not** run the full journey suite on every PR unless you have budget; prefer weekly scheduled live-eval

## What not to host on free tiers

- Full `data/raw` PDF corpus inside the web container
- Local Ollama as the only LLM (no GPU on Render free)
- Long-running ETL as the web process
- Committing `.pre_cjk_sanitize.bak` or debug logs

## Smoke checklist

1. `GET https://<api>/health` → 200  
2. `POST https://<api>/api/query` with a simple status query (e.g. Investment Law 18/2010 amended)  
3. Frontend on Vercel loads and streams an answer  
4. No secrets in the GitHub tree (`git status` clean of `.env`)  

## Legal / data note

Syrian legislation and guides may have source-specific terms. Do **not** assume `data/raw` PDFs are free to redistribute publicly. Prefer shipping sanitized manifests + vectors you control, and link to official sources in the UI.
