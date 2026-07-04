# Syrian Legal AI

Bilingual (Arabic/English) RAG assistant for Syrian legislation and business guides.

**Architecture:** [`final_architecture_v2.1.md`](final_architecture_v2.1.md) (v2.3) — includes full **folder and file guide**  
**Operations manual:** [`docs/operations/operations_manual.md`](docs/operations/operations_manual.md) — TMB tiers, query journey, when to run what  
**Testing strategy:** [`docs/testing_strategy.md`](docs/testing_strategy.md) — quality pyramid, API vs browser journey, CI matrix  
**Production hosting:** [`docs/operations/production_hosting.md`](docs/operations/production_hosting.md)  
**After translation / sanitize:** [`data/REMINDER_AFTER_TRANSLATION.md`](data/REMINDER_AFTER_TRANSLATION.md)

## Folder structure (summary)

```text
backend/          Orchestrator API (:8010) — main_orchestrator.py, orchestrator/, tools/
frontend/         SvelteKit UI (Vercel in prod)
ingestion/        ETL, guides ingest, sync_laws_to_pg
config/           YAML: schema, retrieval profiles, domains, graph, tenants
data/             Manifests (legislation, guides); raw/ is gitignored
migrations/       Postgres SQL (001–005)
scripts/          Ops CLI (sanitize, validate, journey p95, parliament translate)
tests/            Unit + journey + retrieval baselines
docs/operations/  Operations manual, TMB, runbook, hosting
```

| Folder | Role |
|--------|------|
| `backend/orchestrator/` | Intent, plan, execute, guardrails, auth, memory |
| `backend/tools/` | RAG, PG lookup, alias resolver, legal graph, text_clean |
| `backend/app/` | **Deprecated** LangGraph stack (:8000) |
| `archive/` | Old docs/code — reference only |

Every file’s job is listed under **Repository folder structure** in [`final_architecture_v2.1.md`](final_architecture_v2.1.md).

## Local development

```bash
cp .env.example .env
# Start Postgres, Qdrant, orchestrator (:8010), frontend (:5173)
docker compose -f docker-compose.yml -f docker-compose.override.yml up postgres qdrant orchestrator frontend
```

- API: `http://localhost:8010/health`
- UI: `http://localhost:5173` (or your Vite port)
- LLM/embeddings: Ollama on the host (`OLLAMA_BASE_URL` in `.env`)

## Production (free / low-cost)

| Layer | Service |
|-------|---------|
| Frontend | **Vercel** (`frontend/`, set `VITE_PUBLIC_API_URL`) |
| API | **Render** or **Fly** (`Dockerfile.orchestrator` at repo root) |
| Postgres | Neon / Supabase / Render |
| Vectors | Qdrant Cloud |
| LLM | Hosted OpenAI-compatible API (not local Ollama) |

See [`docs/operations/production_hosting.md`](docs/operations/production_hosting.md).

```bash
# Build orchestrator image (from repo root)
docker build -f Dockerfile.orchestrator -t syrian-legal-orchestrator .
```

## Do not commit

Secrets (`.env`), `data/raw` PDFs, `data/_archive`, `*.bak`, debug logs, `test_results.json`. Use `.env.example` as the template.

## License / data

Official Syrian legislation sources may have their own terms. Do not assume `data/raw` PDFs are free to redistribute publicly.
