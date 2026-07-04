# Final Architecture v2.3

This document captures the current Syrian Legal AI architecture as reflected in the active orchestrator modules and supporting ingest/retrieval stack.

**Last updated:** 2026-07-04 — Agentic RAG sprints A–F (query-class profiles, agent policies, eval harness, envelope cache, graph tables, governance) (full PG catalog, incremental ETL), latency plan-shape (light/heavy, tool-only graph, single advisor), UI language, extraction SSE, manifest hygiene (CJK/footers), production hosting path.

### Changelog (v2.2 → v2.3)

- Postgres `laws` catalog fully synced (~2,395 rows); `ENABLE_PG_LAW_LOOKUP=1` default
- Light vs heavy plans: status/tax/guides fast paths; investment/compliance one-LLM advisory
- Tool-only LawGraph / catalog pass-through; `ready_envelope` / `light_format` skip formatter rewrite
- UI `lang` drives answer language; SSE `extraction` trail for frontend
- `text_clean` (CJK + parliament footers); sanitize scripts; biz translate prefers non-Qwen Arabic models

## System overview

The platform is a bilingual Arabic/English Retrieval-Augmented Generation system grounded in Syrian legal sources and business guides. **All user-facing API traffic runs on the orchestrator (FastAPI :8010).** The legacy LangGraph backend on :8000 is deprecated and not required for normal operation.

| Component | Port / location | Role |
|-----------|-----------------|------|
| Frontend (SvelteKit) | 5173 | UI, SSE chat client |
| **Orchestrator (Stack A)** | **8010** | Query, auth, sessions, memory, guardrails |
| Qdrant | 6333 | `sovereign_legal_nodes`, `business_guides`, `user_memories` |
| PostgreSQL | 5432 | Users, sessions, conversation history, **laws catalog (~2,395)** |
| Ollama (host, dev) | 11434 | LLM + BGE-M3 embeddings (prod: hosted OpenAI-compatible API) |
| Legacy backend (Stack B) | 8000 | **Deprecated** — LangGraph agents, retained for reference only |

```text
┌─────────────────────────────────────────────────────────────────┐
│                        CLIENT LAYER                             │
│   SvelteKit (:5173 local / Vercel prod)  ·  REST consumers      │
└────────────────────────────┬────────────────────────────────────┘
                             │  HTTP / SSE  →  :8010 (or public API URL)
┌────────────────────────────▼────────────────────────────────────┐
│              ORCHESTRATOR LAYER  (main_orchestrator.py)         │
│  :8010 · auth · sessions · intent · planner · executor · guards │
│  light/heavy plans · UI lang · extraction SSE · user memory     │
└──────────────┬──────────────────────────┬───────────────────────┘
               │ vector search             │ structured queries
┌──────────────▼───────────┐  ┌───────────▼───────────────────────┐
│      RETRIEVAL LAYER     │  │         PERSISTENCE LAYER          │
│  Qdrant :6333 / Cloud    │  │  PostgreSQL :5432 / managed        │
│  sovereign_legal_nodes   │  │  users · user_sessions             │
│  business_guides         │  │  conversation_messages             │
│  user_memories           │  │  laws (~2,395, ENABLE_PG_LAW_LOOKUP=1) │
└──────────────┬───────────┘  └───────────────────────────────────┘
               │
┌──────────────▼───────────────────────────────────────────────────┐
│                       INGEST LAYER                               │
│  etl_pipeline · business_guides_ingest · sync_laws_to_pg         │
│  BGE-M3 · text_clean · sanitize_manifest_cjk · incremental sync  │
└──────────────────────────────────────────────────────────────────┘
```

**Production topology (free/low-cost):** Vercel (frontend) → Render/Fly (orchestrator Docker) → managed Postgres + Qdrant Cloud + hosted LLM. See [`docs/operations/production_hosting.md`](docs/operations/production_hosting.md).

## Repository shape

**Production path (8010):**

| Module | Purpose |
|--------|---------|
| `backend/main_orchestrator.py` | FastAPI app: `/api/query`, `/api/auth/*`, `/api/sessions/*`, `/health`, `/ready` |
| `backend/orchestrator/agent_orchestrator.py` | Query pipeline entry, guards, memory prefetch, post-turn memory write |
| `backend/orchestrator/planner.py` | Intent-specific step plans |
| `backend/orchestrator/executor.py` | Tool registry, agent dispatch, OutputFormatter |
| `backend/orchestrator/guardrails.py` | Typed envelopes, citation recovery, validation |
| `backend/orchestrator/llm_client.py` | LM Studio / Ollama / ALLaM routing |
| `backend/orchestrator/memory_store.py` | Long-term user memory (Qdrant `user_memories`) |
| `backend/orchestrator/db.py` | Postgres: users, sessions, conversation messages |
| `backend/orchestrator/auth.py` | Google OAuth + JWT session tokens |
| `backend/tools/rag_search.py` | Dual-collection Qdrant search (hybrid) |
| `backend/tools/pg_law_lookup.py` | Postgres laws catalog (alias + law-number + FTS) |
| `backend/tools/alias_resolver.py` | Manifest aliases → `canonical_id` |
| `backend/tools/text_clean.py` | CJK + parliament-site footer stripping |
| `backend/tools/collection_router.py` | Legal vs business-guide routing |

**Legacy path (8000, deprecated):** `backend/app/main.py`, `backend/app/agents/graph.py`, specialist nodes under `backend/app/agents/nodes/`, richer RAG in `backend/app/rag/` (rewrite, rerank, case law — not yet ported to orchestrator).

**Ingest / hygiene:** `ingestion/etl_pipeline.py`, `ingestion/business_guides_ingest.py`, `ingestion/sync_laws_to_pg.py`, `scripts/sanitize_manifest_cjk.py`, `data/translate_biz_manifest.py` (prefer `aya:8b` for AR, not `qwen2.5:7b`), `data/legislation_master.json`, `data/business_guides_master.json`.

## Repository folder structure

High-level tree (production-relevant paths; omit local caches like `.venv`, `node_modules`):

```text
syrian-legal-ai/
├── backend/                 # Orchestrator API (port 8010)
├── frontend/                # SvelteKit UI
├── ingestion/               # ETL, guides ingest, PG sync
├── config/                  # YAML: schema, retrieval, domains, graph, tenants
├── data/                    # Manifests, FAQs, sync state (not raw PDFs in git)
├── migrations/              # Postgres SQL migrations
├── scripts/                 # Ops/CLI utilities
├── tests/                   # Unit, journey, retrieval eval
├── docs/                    # Operations, governance, hosting
├── .github/workflows/       # CI (journey, live retrieval)
├── archive/                 # Deprecated code/docs (reference only)
├── docker-compose*.yml      # Local stack
├── Dockerfile.orchestrator  # Production API image (build from repo root)
├── render.yaml              # Render Blueprint for API
├── .env.example             # Env template (no secrets)
└── final_architecture_v2.1.md
```

### Root files

| Path | Job |
|------|-----|
| `README.md` | Clone, local run, production pointers |
| `final_architecture_v2.1.md` | This architecture document (v2.3) |
| `docker-compose.yml` | Core services: postgres, qdrant, orchestrator, migrate, ingest profile |
| `docker-compose.override.yml` | Local overrides (reload, host Ollama, ports) |
| `docker-compose.prod.yml` | Optional prod-like compose |
| `Dockerfile.orchestrator` | Production image: API + `config/` + manifests (no `data/raw`) |
| `render.yaml` | Render deploy: orchestrator Docker, env placeholders |
| `.env.example` | Documented env vars for local/prod |
| `.gitignore` / `.dockerignore` | Keep secrets, PDFs, backups, caches out of git/images |
| `requirements-orchestrator.txt` | Lightweight API deps (also under `backend/`) |
| `pyproject.toml` | Python project metadata |
| `package.json` | Root npm lock only if present; app lives in `frontend/` |
| `opportunities.json` | Investment opportunity cards (catalog tool) |

### `backend/` — API (Stack A, :8010)

| Path | Job |
|------|-----|
| `main_orchestrator.py` | FastAPI app: `/api/query` (SSE), `/query`, auth, sessions, health, feedback |
| `Dockerfile.orchestrator` | Dev/local image (context `backend/`); prod prefers root `Dockerfile.orchestrator` |
| `Dockerfile` | **Legacy** Stack B image — do not use for new deploys |
| `Dockerfile.eval` | Eval/CI image |
| `requirements-orchestrator.txt` | API dependencies |
| `requirements.txt` | Full/legacy backend deps |
| `orchestrator/` | Query pipeline package (see below) |
| `tools/` | Retrieval and catalog tools (see below) |
| `app/` | **Deprecated** LangGraph Stack B (`:8000`) — reference only |
| `config/`, `data/`, `ingestion/`, `scripts/` | Copies/legacy paths inside backend image context; prefer repo-root `config/`, `data/`, `ingestion/` |

#### `backend/orchestrator/`

| File | Job |
|------|-----|
| `agent_orchestrator.py` | `handle_query`: memory prefetch, plan, execute, guardrails, confidence |
| `planner.py` | Intent + light/heavy plans, graph/PG steps, UI `lang` → `language_mode` |
| `executor.py` | Tool registry, agent dispatch, light_format, ready_envelope, tool-only LawGraph |
| `intent_router.py` | Keyword/LLM intent classification |
| `guardrails.py` | Legal/investment envelopes, citation patch, validation |
| `llm_client.py` | LM Studio / Ollama / ALLaM routing |
| `llm_metrics.py` | Per-call token/latency metrics |
| `schemas.py` | Pydantic request/response/plan types |
| `db.py` | Postgres users, sessions, messages |
| `auth.py` | Google OAuth + JWT |
| `memory_store.py` | Long-term user memory in Qdrant `user_memories` |
| `refinement_loop.py` | Optional retrieval refinement rounds |
| `tracing.py` | Per-step correlation_id timing |
| `metrics.py` | Prometheus-style counters |
| `cache.py` | Retrieval/FAQ cache helpers |
| `mem0_client.py` | Legacy mem0 client (not primary path) |

#### `backend/tools/`

| File | Job |
|------|-----|
| `rag_search.py` | Thin wrapper over hybrid search for plans |
| `hybrid_retrieval.py` | Dense Qdrant + sparse PG/alias fusion |
| `hybrid_fusion.py` | RRF / score fusion |
| `pg_law_lookup.py` | Laws table FTS + alias/law-number match |
| `alias_resolver.py` | Manifest `query_aliases` / law refs → `canonical_id` |
| `collection_router.py` | Route to legal vs `business_guides` collections |
| `legal_graph.py` | Status, amendment chain, article-by-id, `graph_facts` |
| `graph_config.py` | Load `graph_triggers.yaml` |
| `schema_config.py` | Load `legal_node_schema.yaml` field roles |
| `retrieval_config.py` | Load `retrieval_profiles.yaml` |
| `domain_config.py` | Load `domain_detection.yaml` |
| `refinement_config.py` | Load `refinement_policies.yaml` |
| `case_law.py` | Case-law retrieval helpers |
| `tenant_access.py` | Tenant access tiers |
| `text_clean.py` | CJK + parliament footer stripping for display/manifests |
| `rerank.py` | Optional rerank helpers |

### `frontend/` — UI

| Path | Job |
|------|-----|
| `src/routes/[lang]/+page.svelte` | Main chat UI (EN/AR), sources, extraction panel |
| `src/lib/stores/agentStore.js` | SSE client, messages, sessions |
| `src/lib/stores/authStore.js` | Google auth state |
| `src/lib/components/` | Formation stepper, financial dashboard, session history |
| `src/app.html` | HTML shell |
| `vercel.json` | Vercel SvelteKit project config |
| `Dockerfile` | Optional containerized UI (prefer Vercel in prod) |
| `package.json` / `svelte.config.js` / `vite.config.js` | Build toolchain |

### `ingestion/` — data plane jobs

| File | Job |
|------|-----|
| `etl_pipeline.py` | Legislation → Qdrant (`sovereign_legal_nodes`), incremental/hash skip |
| `business_guides_ingest.py` | Guides manifest → Qdrant `business_guides` |
| `sync_laws_to_pg.py` | Manifest → Postgres `laws` (+ amendments) |
| `law_text.py` | PDF read/chunk helpers without heavy torch deps |
| `pack_updater.py` | Post-ingest pack/metadata updates |
| `pipeline.py` | Broader ingest orchestration (case law, official sources) |
| `schema_config.py` | Ingest-side schema helpers |
| `retrieval_router.py` | Ingest-time routing helpers |

### `config/` — runtime YAML

| File | Job |
|------|-----|
| `legal_node_schema.yaml` | Field roles (VECTOR, FILTER, CTX, CITE, GRAPH, PG) |
| `retrieval_profiles.yaml` | Per-intent retrieval profiles / boosts |
| `domain_detection.yaml` | Domain keywords for planner/filters |
| `graph_triggers.yaml` | Status/article patterns → graph tools |
| `refinement_policies.yaml` | Refinement budgets / min confidence |
| `tenant_access.yaml` | Tenant access tiers |

### `data/` — manifests and local corpora

| Path | Job |
|------|-----|
| `legislation_master.json` | Master legislation catalog (canonical_ids, titles, articles metadata) |
| `business_guides_master.json` | Sector/investor guide chunks (EN/AR fields) |
| `case_law_manifest.json` | Case-law entries |
| `sync_state.json` | Incremental ETL document hashes |
| `static_faq.json` / `faqs/` | Static FAQ content |
| `translate_biz_manifest.py` | EN→AR guide translation via Ollama (prefer `aya:8b`) |
| `translate_legislation_manifest.py` | Legislation field translation helpers |
| `REMINDER_AFTER_TRANSLATION.md` | Post-translate / post-sanitize checklist |
| `parliament_ar_match_report.json` | Parliament PDF ↔ manifest match report |
| `taxation_priority_list.json` | Tax-domain priority laws |
| `raw/` | **Not in git** — source PDFs (parliament, guides, gazette) |
| `_archive/` | **Not in git** — old manifests/logs |
| `syria_law/`, `official_sources/`, `thematic/`, `pending_review/` | Source/staging corpora |

### `migrations/` — Postgres

| File | Job |
|------|-----|
| `001_create_laws_table.sql` | Laws table |
| `002_create_opportunities_table.sql` | Opportunities |
| `003_canonical_id.sql` | `canonical_id` column |
| `003_extend_enums.sql` / `003_run_migrations.sh` | Enum/helpers |
| `004_audit_tenant.sql` | Audit / tenant |
| `005_laws_catalog_extend.sql` | Catalog extensions (keywords, etc.) |

### `scripts/` — ops CLI

Representative jobs (not every script listed):

| File | Job |
|------|-----|
| `sanitize_manifest_cjk.py` | Strip CJK + site footers from manifests |
| `validate_retrieval_ids.py` | Smoke expect_retrieval_id cases |
| `verify_pg_sync.py` | Laws row-count check |
| `check_journey_p95.py` | Journey pass rate + p95 gate (`P95_ENFORCE`) |
| `run_live_retrieval_eval.sh` | Live labeled retrieval eval |
| `match_parliament_ar_to_manifest.py` | Match parliament PDFs to manifest |
| `translate_parliament_laws.py` | AR→EN parliament sidecars |
| `export_audit_monthly.py` | Audit export |

### `tests/`

| Path | Job |
|------|-----|
| `test_query_journey.py` | End-to-end journey suite → `test_results.json` |
| `test_orchestrator.py` | Planner/router/guard unit tests |
| `test_refinement_hybrid.py` | Hybrid/recall eval + baseline gate |
| `golden_cases_expanded.py` | Extra golden cases (CAT 10–26) |
| `baselines/` | `retrieval_recall_live.json`, `p95_latency.json` |
| `fixtures/` | Labels and fixtures |
| `query_journey_fixes.txt` | Journey/latency fix log |

### `docs/`

| Path | Job |
|------|-----|
| `operations/operations_manual.md` | **Ops hub** — TMB, query journey, when to run what |
| `operations/production_hosting.md` | GitHub, containers, Vercel/Render/Fly, managed data |
| `operations/rag_architect_followups.md` | Done vs open RAG/ops checklist |
| `operations/runbook.md` | Weekly/monthly cadence quick reference |
| `operations/tmb_loop.md` | Test–Measure–Build loop detail |
| `testing_strategy.md` | Testing architecture — tiers, dual journey paths |
| `governance/` | Audit / incident playbooks |
| `grafana/` | Dashboard assets |
| `retrieval_tuning.md` | Retrieval tuning notes |

### `.github/workflows/`

| File | Job |
|------|-----|
| `journey.yml` | Journey CI (includes ingest steps) |
| `retrieval-live-eval.yml` | Scheduled live retrieval eval |

### `archive/`

Deprecated architecture docs, old Stack B notes, historical material. **Do not use for new work.**

### Local-only (gitignored)

| Path | Job |
|------|-----|
| `.env` | Secrets |
| `.venv/` | Python env |
| `data/raw/` | Source PDFs |
| `test_results.json` | Last journey report |
| `.cursor/debug-*.log` | Agent debug logs |

## API surface (8010)

All frontend traffic targets `VITE_PUBLIC_API_URL` / `VITE_API_URL` → `http://localhost:8010`.

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/api/query` | SSE chat shim → `handle_query()` |
| `POST` | `/query` | Raw JSON orchestrator response (tests, API clients) |
| `POST` | `/api/auth/google` | Google ID token → JWT |
| `GET` | `/api/auth/me` | Current user profile |
| `POST` | `/api/auth/logout` | Client-side logout ack |
| `GET` | `/api/sessions/{user_id}` | Thread list |
| `GET` | `/api/sessions/thread/{thread_id}` | Message history |
| `DELETE` | `/api/sessions/{thread_id}` | Delete thread + messages |
| `GET` | `/health`, `/ready` | Liveness / corpus readiness |

Each successful `/api/query` turn:

1. Upserts `user_sessions` (title, lang, timestamps)
2. Loads prior turns from `conversation_messages` into `conversation_context` (last 6)
3. Prefetches Qdrant `user_memories` when `user_id` is set (not `guest`)
4. Runs orchestrator pipeline
5. Appends user + assistant rows to `conversation_messages`
6. Writes episodic memory to `user_memories` (async, no LLM cost)

## Query lifecycle

```text
POST /api/query (SSE)
  ↓
touch_session · load conversation_context · prefetch user_memories
  ↓
agent_orchestrator.handle_query()
  ↓
Guard 1: out-of-scope
Guard 2: short query
Guard 3: session summary (uses user_memories)
  ↓
route_intent(req) → build_plan(intent, req) → execute_plan(plan)
  ↓
_normalise_risk(final_output) → validate_final_output(...)
  ↓
[CitationGuardAgent correction loop if needed]
  ↓
append conversation_messages · write_interaction_async (user_memories)
  ↓
SSE response to client
```

Step 0 init context passed to all agents includes: `query`, `persona`, `language_mode`, `user_id`, `memory_context`, `memories`, `conversation_context`.

## Planner behavior (current)

Plans are built in `planner.py` from routed intent, `select_plan_profile` (light vs heavy), and query signals. **UI `req.lang`** (`en` / `ar`) sets `language_mode` for natural-language answers.

### Postgres catalog lookup

`ENABLE_PG_LAW_LOOKUP=1` is the **compose default**. Postgres holds the full laws catalog (~2,395 rows) via `ingestion/sync_laws_to_pg.py`.

`pg_law_lookup` uses FTS plus **structured match** (manifest `alias_resolver` + law-number patterns). Light answers **prefer PG catalog hits** over weak RAG passages (e.g. tax evasion → Law 25/2003, not customs).

### Light paths (fast; mostly no LLM)

| Trigger | Steps |
|---------|--------|
| Status / in-force / amended | `pg?` + `check_law_status` + `get_amendment_chain` + **light_format** |
| Tax (simple penalty/rate) | `pg` + `rag` (`skip_synthesis`) + **light_format** |
| Guide-only | `rag` (`skip_synthesis`) + **light_format** |
| Law lookup (light profile) | `pg?` + graph? + `rag` skip_synth + **light_format** |

Light format (`executor._build_light_answer_text`): natural AR/EN from UI lang; PG summaries; demote customs/treaties on tax-evasion queries; strip CJK/footers via `text_clean`; one primary statute; no title-echo bullets.

### Heavy advisory (one synthesis LLM)

| Intent | Steps |
|--------|--------|
| Investment / opportunity | `pg` + `rag` skip_synth + `investment_catalog` (**tool-only**) + **one** `InvestmentAdvisorAgent` + format pass-through |
| Compliance | `pg` + `rag` skip_synth + **one** `InvestmentAdvisorAgent` + format pass-through |
| Legal analysis / heavy law lookup | `pg?` + graph? + `rag` (+ optional LegalResearch) + CitationGuard when needed + format |

**Tool-only agents:** LawGraph on PG/status/amendment/article (no LLM when structured data present). Catalog step does not call advisor LLM.

**Graph `doc_id`:** `alias_resolver` / canonical id first; never bind status tools to `SYR_GUIDE_*`.

**Note:** `MemoryAgent` / `mem0_query` plan step removed. User memory is prefetched in `handle_query()` before plan execution.

## Execution pipeline

`execute_plan()` runs each plan step: optional tool call → agent dispatch. Tool results enrich the step payload (`retrieval_context`, `law_refs_display` for RAG hits).

`OutputFormatterAgent`:

- **`light_format` / `ready_envelope`** — assemble display text without a long LLM rewrite (status, tax light, guides, advisor envelopes)
- **Heavy EN/AR** — prose generation + JSON wrap when no ready envelope

Advisor returns `ready_envelope` (`answer_en` / `answer_ar`, `law_refs_display`); guardrails map investment envelopes and surface those fields on `safe_output`.

## Memory architecture

Two tiers, both on 8010:

| Tier | Storage | Scope | Read | Write |
|------|---------|-------|------|-------|
| **Thread history** | Postgres `conversation_messages` | Per `thread_id` | Before each turn (`conversation_context`) | After each `/api/query` |
| **Long-term user memory** | Qdrant `user_memories` | Per `user_id` | Semantic search at query start | Episodic async after successful turn |

Implementation: `orchestrator/db.py`, `orchestrator/memory_store.py`. Embeddings via Ollama `bge-m3` (same as `rag_search`). Toggle: `ENABLE_USER_MEMORY=1`.

**Not used:** external mem0 HTTP service on `:7437` (removed from orchestrator).

**Deferred:** LLM fact consolidation (`consolidate_async` from legacy `app/memory/store.py`) — episodic writes only for now.

Legacy Stack B `app/memory/store.py` writes to the same `user_memories` collection if :8000 is run; data is compatible.

## Guardrails

`guardrails.py` builds typed legal and investment envelopes. Legal outputs force `is_legal_advice: false`. Investment/compliance intents require disclaimers and normalized risk levels.

Fast-path: `patch_missing_law_refs()` injects refs from retrieval intermediate steps before invoking CitationGuard LLM correction. `CITATION_GUARD_MAX_ROUNDS` defaults to 1 in development/test.

## Agents and roles

| Agent | Main role | Live usage |
|-------|-----------|------------|
| LawGraphAgent | PG/status/amendment/article tools | **Tool-only** pass-through when structured data present (no LLM) |
| RetrievalPassAgent | Pass RAG hits without synthesis | Light plans (`skip_synthesis`) |
| LegalResearchAgent | Synthesize from `[LEGAL]` / `[GUIDE]` tagged context | Heavy law / analysis paths |
| InvestmentAdvisorAgent | Investment/compliance advisory + risk | **One** LLM step on heavy advisory; catalog step is tool-only |
| ImpactCheckAgent | Language / impact metadata | Largely removed from default advisory plans (folded into advisor) |
| CitationGuardAgent | Fix guardrail violations | Heavy paths / repair loop; fail-open on bad JSON; skipped for `ready_envelope` |
| OutputFormatterAgent | Final envelope | Terminal step; **light_format** / **ready_envelope** skip long rewrite |
| ~~MemoryAgent~~ | ~~Summarize mem0 context~~ | **Removed from plans** — memory prefetched in `handle_query()` |

## Legacy Stack B (:8000)

`backend/app/main.py` serves a deprecated LangGraph pipeline (`supervisor` → specialist nodes). Still present in repo for reference and advanced RAG features not yet ported:

- Query rewrite / cross-encoder rerank
- Thematic hints, topic documents, case law
- LangGraph Postgres checkpointer (superseded by `conversation_messages` on 8010)

**Do not start** the `backend` compose service for normal development. Frontend no longer depends on :8000.

To run the stack:

```bash
docker compose -f docker-compose.yml -f docker-compose.override.yml up orchestrator frontend postgres qdrant
```

## Frontend and environment

| Variable | Default | Purpose |
|----------|---------|---------|
| `VITE_PUBLIC_API_URL` | `http://localhost:8010` | Chat + sessions |
| `VITE_API_URL` | `http://localhost:8010` | Auth |
| `GOOGLE_CLIENT_ID` | — | Google OAuth (orchestrator) |
| `SESSION_SECRET` | — | JWT signing |
| `ENABLE_USER_MEMORY` | `1` | Qdrant user memory |
| `ENABLE_PG_LAW_LOOKUP` | `1` | Full laws catalog in planner (compose default) |
| `P95_ENFORCE` | `1` (use `0` on local Ollama) | Journey latency gate vs correctness-only |
| `POSTGRES_URL` | — | Sessions + auth + laws |
| `QDRANT_URL` | — | RAG + user memory |
| `OLLAMA_BASE_URL` / `LLM_BASE_URL` | host Docker gateway (dev) | Prod: hosted OpenAI-compatible API |
| `OLLAMA_MODEL` (biz translate) | prefer `aya:8b` | Avoid `qwen2.5:7b` for Arabic fields (CJK bleed) |

## Frontend SSE contract

`POST /api/query` streams events consumed by `frontend/src/lib/stores/agentStore.js`:

| Field | Purpose |
|-------|---------|
| `content` | Final answer text (UI language) |
| `sources` | Citation cards (title, article, snippet; CJK/footer cleaned) |
| `translation_quality` | Tier + disclaimer |
| **`extraction`** | Step trail for “How this answer was built” (label, detail, duration_ms, tool, agent) |
| `plan_profile` | `light` / `heavy` |
| `correlation_id` | Tracing / feedback |

## Current implementation notes

- Compliance intents validate as investment-style envelopes in `validate_final_output()` — licensing questions may carry investment disclaimers.
- Hybrid retrieval (`hybrid_retrieval.py`) fuses dense Qdrant + sparse PG/alias; light answers still **prefer PG catalog** when on-topic (tax evasion → Law 25/2003, not customs).
- Manifest hygiene: `scripts/sanitize_manifest_cjk.py` + `tools/text_clean.py` (CJK + parliament site footers). **Re-embed after sanitize** so Qdrant payloads match disk.
- Post-translation / post-sanitize: see `data/REMINDER_AFTER_TRANSLATION.md` and **Remaining work** below.
- Production packaging: `.env.example`, root `.dockerignore`, `docs/operations/production_hosting.md`.


The system uses two Qdrant collections, `sovereign_legal_nodes` for primary legal materials and `business_guides` for operational or sector guidance, and the routing layer decides whether to search one or both.[cite:140] The ingest pipeline uses bilingual combined embeddings, deterministic `uuid5` point IDs, Arabic normalization, article-aware chunking, and incremental sync via `data/sync_state.json`.[cite:140]

### Embedding vs payload in Qdrant

Each Qdrant point has two distinct parts:

| Part | What it is | When it matters |
|------|------------|-----------------|
| **Embedding (vector)** | 1024-dim BGE-M3 vector baked at **ingest** by `ingestion/etl_pipeline.py` | **Stage 1 search** — cosine similarity vs the query embedding |
| **Payload** | JSON metadata stored alongside the vector | **Filters**, **post-search reranking**, **LLM context**, **citations** — not cosine similarity unless that text was also embedded |

**Rule:** At search time Qdrant compares **query vector ↔ stored vector**. Payload fields do not affect similarity unless their text was included when the vector was built.

### What is embedded at ingest (`sovereign_legal_nodes`)

**Article points** — encoded text:

```text
{prefix metadata}
Arabic: {PDF Arabic text}
English: {PDF English text or "English translation pending/unavailable."}
```

**Prefix** (from `legislation_master.json` document fields, prepended to every article chunk):

`title_en`, `reference`, `title_ar`, `keywords`, `topics`, `thematic_tags`, `issue_area`, `subtopic`, `summary_en`, `summary_ar`, `query_aliases` (first 12)

**Overview points** — encoded text = prefix + formatted overview block built from curated descriptive/register metadata (titles, summaries, validity, scope, provisions, historical context, etc.). Created only when a document has SYRIA.LAW-style metadata.

**Not embedded:** nested `articles.{n}.*` from `legislation_master.json` (article summaries/keywords in the manifest are ignored by ETL today). Statutory body text always comes from PDF extraction (`files.ar` / `files.en`) or `text_raw`.

### Incremental re-ingest after translation

| Command | When to use |
|---------|-------------|
| `python ingestion/etl_pipeline.py --incremental` | After updating `legislation_master.json` — only re-processes documents whose MD5 hash changed |
| `python ingestion/etl_pipeline.py --canonical-id SYR_LAW_…` | Single-law targeted re-ingest |
| `python ingestion/etl_pipeline.py --recreate` | Full clean rebuild (drops collection) — only when starting over |

Per-document ingest is an authoritative replace: `_delete_document(canonical_id)` then upsert all points for that law.

### Retrieval flow (two paths)

```text
User query
  ↓
Embed query (BGE-M3 via Ollama)
  ↓
Qdrant vector search (+ optional payload filters)
  ↓
┌─────────────────────────────┬──────────────────────────────────┐
│ Orchestrator rag_search     │ LegalResearch agent path         │
│ (tools/rag_search.py)       │ (app/rag/db_client.py +          │
│                             │  app/agents/nodes/legal_research)│
├─────────────────────────────┼──────────────────────────────────┤
│ Sort by cosine score only   │ + status filter                  │
│ Optional domain filter      │ + title-match boost on payload   │
│ score_threshold 0.45        │ + cross-encoder rerank           │
└─────────────────────────────┴──────────────────────────────────┘
  ↓
Format context for LLM (text + titles + citations)
  ↓
Answer + law_refs_display
```

### Field legend (retrieval roles)

**Canonical config:** [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml) — field roles (VECTOR, FILTER, CTX, CITE, GRAPH, PG_ONLY) for `sovereign_legal_nodes`, `business_guides`, `case_law`, `official_sources`. Runtime: [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml), domain: [`config/domain_detection.yaml`](config/domain_detection.yaml).

```text
legal_node_schema.yaml
  ├── sovereign_legal_nodes  → etl_pipeline (build_vector_body, build_law_payload)
  ├── business_guides        → business_guides_ingest
  ├── case_law               → pipeline.ingest_case_law
  └── official_sources       → pipeline.ingest_official_sources

domain_detection.yaml → planner._detect_domain / refinement_loop
refinement_policies.yaml → min_confidence_exit per intent
graph_triggers.yaml → force_graph_on_status + graph_tool_specs_for_query
```

| Symbol | Meaning |
|--------|---------|
| **VEC** | Baked into stored embedding (affects cosine similarity) |
| **FILT** | Qdrant pre-filter at search time |
| **BOOST** | Post-vector title/metadata boost (`legal_research.py` only) |
| **RERANK** | Cross-encoder input text (`app/rag/reranker.py`) |
| **CTX** | Sent to LLM as answer context |
| **CITE** | Citation / display refs only |
| **—** | Stored in payload but not used in retrieval pipeline |
| **❌** | Not ingested into Qdrant |

### `legislation_master.json` — document fields

Source: `data/legislation_master.json` → ingested by `ingestion/etl_pipeline.py` → collection `sovereign_legal_nodes`.

| Field | In Qdrant? | VEC | FILT | BOOST | RERANK | CTX | CITE |
|-------|:----------:|:---:|:----:|:-----:|:------:|:---:|:----:|
| `_schema.*` | ❌ | — | — | — | — | — | — |
| `canonical_id` | payload | — | ✅ | ✅ | — | — | ✅ |
| `title_ar` | payload | ✅ | — | ✅ | ✅ | ✅ | ✅ |
| `title_en` | payload | ✅ | — | ✅ | ✅ | ✅ | ✅ |
| `title_official_en` | payload if present | ✅ overview | — | — | — | overview | — |
| `law_number` | payload | — | — | ✅ | — | — | ✅ |
| `year` | payload | — | — | ✅ | — | — | ✅ |
| `domain` | payload | — | ✅ | — | — | — | — |
| `status` | payload | — | ✅* | — | — | ✅** | ✅ |
| `validity` | payload | ✅ overview | — | — | — | overview | — |
| `scope` | payload | ✅ overview | — | — | — | overview | — |
| `type_of_text` | payload | ✅ overview | — | — | — | overview | — |
| `instrument_type` | payload | ✅ overview | — | — | — | overview | ✅ |
| `instrument_kind_ar` | ❌ | — | — | — | — | — | — |
| `promulgation_date` | payload | ✅ overview | — | — | — | overview / official | — |
| `adopted_date` | payload | ✅ overview | — | — | — | overview | — |
| `reference` | payload | ✅ | — | ✅ | ✅ | overview | — |
| `summary_en` | payload | ✅ | — | — | — | overview | — |
| `summary_ar` | payload | ✅ | — | — | — | overview | — |
| `keywords` | payload | ✅ | — | ✅ | — | — | — |
| `topics` | payload | ✅ | — | ✅ | — | overview | — |
| `thematic_tags` | payload | ✅ | — | — | — | overview | — |
| `issue_area` | payload | ✅ | — | — | — | overview | — |
| `subtopic` | payload | ✅ | — | — | — | overview | — |
| `query_aliases` | payload | ✅ (first 12) | — | — | — | — | — |
| `date_of_promulgation` | payload | ✅ overview | — | — | — | overview | — |
| `relevant_provisions` | payload | ✅ overview | — | — | — | overview | — |
| `related_legislation` | payload | ✅ overview | — | — | — | overview | — |
| `historical_context` | payload | ✅ overview | — | — | — | overview | — |
| `effective_date` | payload | — | — | — | — | ✅** | — |
| `amended_by` | payload | — | — | — | — | ✅** | — |
| `amendment_note` | payload | — | — | — | — | ✅** | — |
| `supersedes` / `superseded_by` | payload | — | — | — | — | — | — |
| `parliament_nid` | payload | — | — | — | — | — | — |
| `files` | 📁 source | — | — | — | — | — | — |
| `text_raw` | 📁 source | → VEC body | — | — | — | ✅ | — |
| `_inline_text_ar` | ❌ | — | — | — | — | — | — |
| `has_pdf` | ❌ | — | — | — | — | — | — |
| `detail_url` | ❌ | — | — | — | — | — | — |
| `source_year_bucket` | ❌ | — | — | — | — | — | — |
| `enriched_by` | ❌ | — | — | — | — | — | — |
| `syria_law_source` | ❌ | — | — | — | — | — | — |
| `translation_meta` | ❌ | — | — | — | — | — | — |
| `issuer` | ❌ | — | — | — | — | — | — |
| `images` | ❌ | — | — | — | — | — | — |
| `articles` (nested dict) | ❌ | — | — | — | — | — | — |
| `article_overrides` | payload per art. | — | — | — | — | ✅** | — |
| `related_canonical_ids` | payload | — | — | — | — | — | — |
| `document_type` | payload | — | — | — | — | ✅ | — |
| `version` / `last_updated` | payload | — | — | — | — | — | — |

\* `status` filter (`in_force`, `amended`) applies in `backend/app/rag/db_client.py` (LegalResearch path) but **not** in orchestrator `tools/rag_search.py`.

\** Via `amendment_banner()` in LegalResearch context building.

**Register fields** (`instrument_type_code`, `issuing_authority`, `legislative_term`, `category`, `subject_classification`, `entry_into_force_date`, `end_of_application_date`, `application_note`, `repealed_text_reference`, etc.) — ingested into payload and overview embedding **when present** on the document; not used as search filters.

### PDF-derived Qdrant fields (not in JSON, created at ingest)

| Qdrant field | Source | VEC | FILT | RERANK | CTX | CITE |
|--------------|--------|:---:|:----:|:------:|:---:|:----:|
| `text_arabic` | PDF `files.ar` or `text_raw` | ✅ | — | ✅ | ✅ | — |
| `text_english` | PDF `files.en` or sidecar `*_en_translated.json` | ✅ | — | ✅ | ✅ | — |
| `article_number` | Parsed article key or `"overview"` | — | ✅ | — | ✅ | ✅ |

### Nested `articles.{number}.*` (manifest only — not in Qdrant today)

| Field | In Qdrant? | Notes |
|-------|:----------:|-------|
| `article_domain` | ❌ | Enrichment metadata only |
| `article_sub_domain` | ❌ | |
| `colloquial_law_name` | ❌ | |
| `keywords_ar` | ❌ | |
| `keywords_en` | ❌ | Populated by `data/translate_legislation_manifest.py` but ETL does not read it |
| `article_summary_ar` | ❌ | |
| `article_summary_en` | ❌ | Populated by translation script; no retrieval effect until ETL extended |

### Translation → retrieval impact

| Translated field (`translate_legislation_manifest.py`) | Changes embedding? | Changes retrieval? |
|--------------------------------------------------------|:------------------:|--------------------|
| `title_en` | ✅ | Better cosine match + title boost + rerank header + citations |
| `summary_en` | ✅ | Better cosine match on prefix and overview points |
| `article_summary_en` | ❌ | No effect until ETL injects into embed string |
| `keywords_en` (article) | ❌ | No effect until ETL reads nested `articles` |

Recommended post-translation command: `python ingestion/etl_pipeline.py --incremental` (not `--recreate`).

### Orchestrator `rag_search` — payload usage summary

Implemented in `backend/tools/rag_search.py` and consumed by `backend/orchestrator/executor.py`:

| Stage | Fields used |
|-------|-------------|
| **Filter** | `domain` (optional, legal collection only) |
| **Rank** | Hybrid RRF/weighted fusion + optional cross-encoder rerank |
| **LLM context** | `text_arabic`, `text_english`, `title_en`, `title_ar`, `article_number`, `document_id` |
| **Citations** | `document_id`, `law_number`, `article_number`, `title_ar`, `title_en` |

## Retrieval v2 (hybrid RRF)

Implemented in [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py); thin wrapper [`backend/tools/rag_search.py`](backend/tools/rag_search.py).

```text
query → dense_search (Qdrant + ACL filters)
      → sparse_search (PG FTS + alias_resolver)
      → fuse_ranklists (RRF or weighted)
      → rerank_hits (optional cross-encoder)
      → top-k hits + dense_count / sparse_count / fused_count
```

| Env | Role |
|-----|------|
| `HYBRID_RRF_K` | RRF constant (default 60) |
| `HYBRID_FUSION` | `rrf` or `weighted` |
| `RAG_HYBRID_FTS` | Enable sparse PG leg |
| `HYBRID_LEXICAL_SPARSE_MIN` / `HYBRID_SEMANTIC_DENSE_MIN` | `classify_retrieval_profile()` thresholds |

`classify_retrieval_profile()` drives refinement query templates in [`refinement_loop.py`](backend/orchestrator/refinement_loop.py).

Tuning: [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md), [`tests/fixtures/retrieval_labels.json`](tests/fixtures/retrieval_labels.json).

## Agentic refinement loop

[`backend/orchestrator/refinement_loop.py`](backend/orchestrator/refinement_loop.py) runs after initial `execute_plan` when confidence is below `min_confidence_exit` from [`config/refinement_policies.yaml`](config/refinement_policies.yaml):

1. **Retrieve** — `search_with_stats()` with profile-aware query refinement
2. **Synthesize** — re-execute plan
3. **Verify** — `compute_confidence()` + `validate_final_output()`
4. **Stop** — `min_confidence_exit`, confidence improved, `max_rounds`, `no_new_hits`, or intent-specific latency budget

Stop reasons are recorded in `intermediate` as `refinement_round` steps and in journey `refinement_rounds`.

| Intent class | Typical max rounds | Budget |
|--------------|-------------------|--------|
| `LEGAL_ANALYSIS`, `COMPLIANCE_CHECK` | 3 | 60s |
| `LAW_LOOKUP`, amended-law | 2 | 45s |
| Light guides / FAQ | 0–1 | 15s |

Plateau (`no_new_hits`) surfaces warning `corpus_may_lack_specific_guidance` to the client.

## Legal graph and graph_facts

Tools in [`backend/tools/legal_graph.py`](backend/tools/legal_graph.py): `get_article_by_id`, `check_law_status`, `get_amendment_chain` (BFS depth 5).

Planner [`_maybe_graph_steps`](backend/orchestrator/planner.py) prepends status + amendment chain steps when status keywords match, `document_id` resolves (hits or alias), and `require_graph` or `force_graph_on_status()` from [`graph_triggers.yaml`](config/graph_triggers.yaml).

`build_graph_facts()` reads `runtime.graph_fields` from schema for structured fact payloads.

Executor injects:
- Text context: `[GRAPH:*]` tags in `retrieval_context`
- Structured: `graph_facts` list (`law_id`, `article`, `status`, `in_force`, `amended_by`, `source_tool`) for synthesis agents

CAT 7 journey cases use `expect_graph_tool` assertions.

## Governance and tenants

- Policy config: [`config/tenant_access.yaml`](config/tenant_access.yaml) via [`backend/tools/tenant_access.py`](backend/tools/tenant_access.py)
- Audit: `query_audit.tenant_id`, `access_tiers` (migration `004`)
- Monthly cadence: [`docs/governance/audit_review.md`](docs/governance/audit_review.md) and [`docs/operations/operations_manual.md`](docs/operations/operations_manual.md)
- CI: journey pass rate, p95 latency, offline retrieval recall, refinement rules

### LegalResearch path — additional payload usage (legacy Stack B)

Implemented in `backend/app/rag/db_client.py`, `backend/app/agents/nodes/legal_research.py`, `backend/app/rag/reranker.py`:

| Stage | Fields used |
|-------|-------------|
| **Filter** | `status`, `domain`, `document_id`, `article_number` (`overview`) |
| **Boost** | `title_en`, `title_ar`, `reference`, `keywords`, `topics`, `law_number`, `year`, `document_id`, `article_number` |
| **Rerank** | `text_arabic`, `text_english`, `title_ar`, `title_en`, `reference` |
| **Context** | above + `status`, `amended_by`, `effective_date`, `amendment_note`, `instrument_type`, `promulgation_date` (official sources) |
| **Citations** | `document_id`, `law_number`, `year`, `title_ar`, `title_en`, `article_number`, `instrument_type` via `provision_citation()` |

## Retrieval and data

Primary collections: `sovereign_legal_nodes` (~33k points after incremental ETL), `business_guides`, `user_memories`. Ingest uses bilingual embeddings, deterministic ids, and `data/sync_state.json`. Manifests are sanitized for CJK and parliament footers; **re-embed after sanitize** so Qdrant payloads match disk.

Graph tools resolve `document_id` via **alias first**, never `SYR_GUIDE_*` for status/amendment.

## Remaining work (prioritized)

### P0 — Data freshness

1. Re-embed after manifest sanitize:
   ```bash
   python3 ingestion/etl_pipeline.py --incremental
   python3 ingestion/business_guides_ingest.py
   python3 ingestion/sync_laws_to_pg.py --incremental
   python3 scripts/verify_pg_sync.py
   python3 scripts/validate_retrieval_ids.py
   ```
2. Re-translate business guides (non-Qwen), then ingest:
   ```bash
   FORCE_RETRANSLATE=1 OLLAMA_MODEL=aya:8b python3 data/translate_biz_manifest.py
   python3 ingestion/business_guides_ingest.py
   ```

### P1 — Quality / retrieval

3. Tax evasion article depth (Law 25/2003 penalty text in chunks, not publication-only art. 21).
4. RAG profile boosts for tax vs customs after re-embed (`config/retrieval_profiles.yaml`).
5. Full journey re-run; `P95_ENFORCE=0` locally if needed.

### P2 — Content scale

6. Parliament AR→EN sidecars (~1,877 PDFs; `scripts/translate_parliament_laws.py`).
7. Nine SYRIA.LAW laws missing from parliament corpus — sourcing.
8. Legislation enrichment pipelines: CJK-reject like biz translate.

### P3 — Platform / CI

9. Confirm GitHub Actions journey / live-eval workflows.
10. Optional Prometheus metrics scrape.
11. Optional advisory Phase 3 (cache, streaming, faster model).

### P4 — Production packaging

12. Repo hygiene (`.gitignore`, `.dockerignore`, `.env.example`) — see below and hosting guide.
13. Deploy: Vercel frontend + Render/Fly orchestrator + managed PG/Qdrant + hosted LLM.
14. Smoke: `/health` + one `/api/query` against cloud deps.


## Agentic RAG roadmap (July 2026)

Config-first increments on hybrid RRF, graph, light/heavy plans, and guardrails. Plan reference: agentic RAG next sprints (July 2026).

| Sprint | Deliverable | Key paths |
|--------|-------------|-----------|
| A | Query-class retrieval profiles + fusion weights + labeled set | `config/retrieval_profiles.yaml`, `tests/fixtures/retrieval_labels_v2.json` |
| B | Agent tool policies + critique / targeted retrieval | `config/agent_tool_policies.yaml`, `refinement_loop.py` |
| C | Multi-dim agent eval harness | `scripts/run_agent_eval.py`, `output/agent_eval_report.json` |
| D | Model routing + envelope semantic cache | `LLM_MODEL_FAST`, `orchestrator/cache.py` |
| E | Case law links + graph tables in answers | `graph_triggers.yaml`, light-answer markdown table |
| F | Tenant profiles + audit + feedback→eval | `tenant_access.yaml`, `query_audit` columns, `feedback_to_eval.py` |

Tuning: [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md). Ops checkboxes: [`docs/operations/rag_architect_followups.md`](docs/operations/rag_architect_followups.md).

**Done (do not re-open):** Sprint 2 data plane; latency plan-shape; ready envelopes; extraction UI; manifest sanitize scripts.

## Production packaging (summary)

| Concern | Approach |
|---------|----------|
| GitHub | Clean repo; never commit `.env`, `data/raw`, `*.bak`, debug logs |
| Containers | `Dockerfile.orchestrator` only for public API |
| Frontend | Vercel (`frontend/vercel.json`) |
| API | Render/Fly Docker (`render.yaml` → orchestrator image) |
| Data | Managed Postgres + Qdrant Cloud; ingest as one-off job |
| LLM | Hosted OpenAI-compatible API (not local Ollama on free PaaS) |

Full playbook: [`docs/operations/production_hosting.md`](docs/operations/production_hosting.md).
