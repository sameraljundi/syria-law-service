---
name: Deploy Options Comparison
overview: Phased deploy — local staging → prod container → $0 cloud demo (Phase 3) → production GA with always-on embed, auth, monitoring (Phase 4). Option C GPU VM deferred unless needed.
todos:
  - id: phase1-local-staging
    content: "Phase 1 ($0): Local staging — stack up, Tier 0/1 smoke, 2 EN + 2 AR queries, mem_t multi-turn, export .env.staging checklist"
    status: completed
  - id: phase2-container-staging
    content: "Phase 2 ($0): Build Dockerfile.orchestrator locally, run orchestrator from image (no bind-mount), verify /health /ready /api/query against local PG+Qdrant+Ollama"
    status: completed
  - id: phase2b-frontend-build
    content: "Phase 2b ($0): npm run build frontend with VITE_PUBLIC_API_URL=http://localhost:8010; preview prod bundle locally"
    status: completed
  - id: phase3-cloud-free
    content: "Phase 3 (~$0): Neon + Qdrant Cloud free tiers; sync data from laptop; Render free API + Vercel free frontend"
    status: completed
  - id: phase3-embed-llm
    content: "Phase 3 ($0 min): Groq free LLM + Mac Ollama via Cloudflare tunnel for bge-m3 embeds (staging only); or Oracle Always Free VM for persistent $0 embed"
    status: completed
  - id: phase3-cors-pr
    content: "Phase 3 prep: CORS_ORIGINS env in main_orchestrator.py (small PR before Vercel deploy)"
    status: completed
  - id: phase4-embed-production
    content: "Phase 4: Always-on bge-m3 embed service (Oracle Free VM or EMBEDDING_BASE_URL adapter); remove Mac tunnel dependency"
    status: completed
  - id: phase4-auth
    content: "Phase 4: Production Google OAuth — Cloud Console app, Vercel redirect URIs, GOOGLE_CLIENT_ID + SESSION_SECRET on Render/Vercel"
    status: completed
  - id: phase4-always-on
    content: "Phase 4: Upgrade Render to Starter (or Fly) for no cold start; optional custom domain + TLS on Vercel"
    status: completed
  - id: phase4-ops
    content: "Phase 4: Monitoring (/metrics alerts), cloud smoke + weekly journey subset, legal disclaimer, governance audit export"
    status: completed
isProject: false
---

# Phased deploy plan — local → container → cloud demo → production GA

Your path:

1. **Phase 1–2** — Validate locally + prod Docker image ($0)
2. **Phase 3** — Public staging demo on free tiers (~$0)
3. **Phase 4** — **Full end-user production** after Phase 3 succeeds

Option C (GPU VM) remains deferred unless Groq/embed latency or Arabic quality requires it.

---

## All four phases

```mermaid
flowchart LR
  P1[Phase1_Local]
  P2[Phase2_Container]
  P3[Phase3_CloudDemo]
  P4[Phase4_ProductionGA]
  P1 --> P2 --> P3 --> P4
```

| Phase | Audience | Cost | End-user ready? |
|-------|----------|------|-----------------|
| **1** Local staging | You / dev | $0 | No |
| **2** Container staging | You / dev | $0 | No |
| **3** Cloud demo | Stakeholders, pilot testers | ~$0 | **Partial** — works but fragile |
| **4** Production GA | Public / real users | ~$10–35/mo min | **Yes** |

---

## Phase 1 — Local staging ($0)

**Goal:** Treat your Mac as staging. Fix issues before any cloud spend.

**Stack:**

```bash
COMPOSE_FILE=docker-compose.yml docker compose up -d postgres qdrant orchestrator frontend
```

Ollama on Mac (`OLLAMA_BASE_URL=http://host.docker.internal:11434`).

**Checklist**

| Step | Command / action | Pass criteria |
|------|------------------|---------------|
| Health | `curl -sf http://localhost:8010/health` | 200 |
| Ready | `curl -sf http://localhost:8010/ready` | qdrant points > 0, postgres ok, ollama_embed ok |
| Tier 0 | `PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 0` | Pass |
| Tier 1 | `python3 scripts/tmb_loop.py --tier 1` | Recall baseline OK |
| UI smoke | `http://localhost:5173/en` | 1 EN + 1 AR query stream |
| Multi-turn | Playwright `-g "Multi-Turn Memory"` | mem_t2 passes |
| Journey subset | `P95_ENFORCE=0 python3 tests/test_query_journey.py --failed-only` | Optional |

**Exit gate:** `/ready` green + 2 queries (EN + AR) + no blocker journey failures.

---

## Phase 2 — Container staging ($0)

**Goal:** Run the **same image Render will use** — no dev bind-mounts.

```bash
docker build -f Dockerfile.orchestrator -t syrian-legal-orchestrator:staging .
docker compose stop orchestrator
docker run --rm -p 8010:8010 --network syrian-legal-ai_sovereign_net \
  -e POSTGRES_URL=postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db \
  -e QDRANT_URL=http://qdrant:6333 \
  -e OLLAMA_BASE_URL=http://host.docker.internal:11434 \
  -e LLM_MODEL=qwen2.5:7b \
  -e ENABLE_PG_LAW_LOOKUP=1 -e ENABLE_USER_MEMORY=1 \
  -e SESSION_SECRET=staging-local-secret \
  syrian-legal-orchestrator:staging
```

**Frontend prod build:**

```bash
cd frontend && VITE_PUBLIC_API_URL=http://localhost:8010 npm run build && npm run preview
```

**Exit gate:** Prod image SSE 200; prod frontend build queries API successfully.

---

## Phase 3 — Cloud demo / staging (~$0)

**Goal:** Shareable HTTPS URL for demos and pilot users. **Not GA.**

| Service | Free tier |
|---------|-----------|
| Vercel (frontend) | $0 |
| Render (API) | $0 (cold start) |
| Neon (Postgres) | $0 |
| Qdrant Cloud | $0 |
| Groq (LLM) | $0 (light use) |
| Embeddings | Mac tunnel or Oracle Free VM |

**Prerequisites:** Neon migrations 001–005; Qdrant sync from laptop; [`render.yaml`](render.yaml) + [`Dockerfile.orchestrator`](Dockerfile.orchestrator); `CORS_ORIGINS` env PR.

**Cloud smoke only (not full 104-case journey):** health → 1 EN query → 1 AR query → mem_t1→t2.

**Exit gate:** Phase 3 smoke passes on Vercel + Render. **Then proceed to Phase 4.**

---

## Phase 4 — Production GA (full solution)

**Goal:** Real end users can rely on the app **24/7** with auth, persistent embeddings, session history, and acceptable latency — no Mac dependency.

**Trigger:** Phase 3 cloud smoke green for 1–2 weeks OR explicit go-live decision.

```mermaid
flowchart TB
  User[EndUser] --> Vercel[Vercel_Prod]
  Vercel --> API[Render_Starter_or_Fly]
  API --> Neon[Neon_Postgres]
  API --> Qdrant[Qdrant_Cloud]
  API --> LLM[Groq_or_HostedLLM]
  API --> Embed[AlwaysOn_bge_m3]
  API --> Auth[Google_OAuth]
```

---

### 4.1 Embeddings — remove Mac tunnel (required)

**Problem in Phase 3:** `bge-m3` via Mac Ollama tunnel — queries fail when Mac sleeps.

**Production options (pick one):**

| Option | Cost | Action |
|--------|------|--------|
| **A — Oracle Always Free ARM VM** | $0/mo | Install Ollama + `ollama pull bge-m3`; firewall allow Render IP; `OLLAMA_BASE_URL=https://embed.yourdomain.com` |
| **B — Small VPS (Hetzner/DO)** | ~$4–6/mo | Same as A; more reliable bandwidth |
| **C — Code: `EMBEDDING_BASE_URL` adapter** | Dev time + host | PR in [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) + [`memory_store.py`](backend/orchestrator/memory_store.py); must use **same bge-m3 vector space** as ingested Qdrant data |

**Deliverables:**
- `/ready` → `ollama_embed.ok: true` without Mac running
- Ingest re-run not required if same model + dimensions

---

### 4.2 Authentication — Google sign-in (required for full UX)

**Already built:**
- Backend: [`/api/auth/google`](backend/main_orchestrator.py), `/api/auth/me`, `/api/auth/logout`, JWT sessions
- Frontend: [`authStore.js`](frontend/src/lib/stores/authStore.js), Google button in [`+page.svelte`](frontend/src/routes/[lang]/+page.svelte)
- Sessions: Postgres via [`orchestrator/db.py`](backend/orchestrator/db.py); session history in [`SessionHistory.svelte`](frontend/src/lib/components/SessionHistory.svelte)
- User memory: `ENABLE_USER_MEMORY=1` + mem0-style vectors per authenticated user

**Production setup checklist:**

| Step | Where |
|------|-------|
| Create Google Cloud OAuth client (Web) | Google Cloud Console |
| Authorized JS origins | `https://your-app.vercel.app`, custom domain |
| Authorized redirect URIs | Same + any preview URLs you need |
| `GOOGLE_CLIENT_ID` | Render env + Vercel `VITE_GOOGLE_CLIENT_ID` |
| `SESSION_SECRET` | Strong random; Render only (never frontend) |
| Test sign-in → session list → multi-turn with same `user_id` | Vercel prod URL |

**Guest mode:** Still works without login; auth unlocks **saved sessions + cross-device history + user memory**.

---

### 4.3 Always-on API — no cold starts (required)

| Phase 3 | Phase 4 |
|---------|---------|
| Render **free** (spins down) | Render **Starter ~$7/mo** or Fly.io equivalent |
| First query 30–90s+ | Warm responses; p95 toward [`docs/slos.md`](docs/slos.md) targets |

**Also set:**
- `LLM_BASE_URL` → Groq (free tier OK for moderate traffic) or paid OpenRouter/Together for Arabic quality
- `LLM_MODEL` → production model (test Arabic synthesis quality)
- `LLM_MODEL_AR` / ALLaM routing if Arabic-heavy users (may need Ollama on embed VM or separate Arabic endpoint)

---

### 4.4 Frontend — production polish

| Item | Action |
|------|--------|
| Custom domain | Vercel → `legal.yourdomain.com` (optional, ~$0 if you own domain) |
| `VITE_PUBLIC_API_URL` | Production Render URL |
| `VITE_GOOGLE_CLIENT_ID` | Production OAuth client |
| Legal disclaimer | Ensure UI shows non-advice disclaimer (verify in EN + AR pages) |
| Error UX | Friendly message when API/embed down (not raw "Failed to fetch") |

---

### 4.5 Data plane — production hardening

| Item | Action |
|------|--------|
| Postgres | Neon free OK for early GA; upgrade if session volume grows |
| Qdrant | Free tier OK for ~33k vectors; monitor point count via `/ready` |
| Catalog sync | Schedule `sync_laws_to_pg.py --incremental` after manifest updates (monthly or CI) |
| Vector refresh | Re-run `etl_pipeline.py` + `business_guides_ingest.py` when legislation changes |
| Backups | Neon auto-backup; export Qdrant snapshot before major re-ingest |

---

### 4.6 Features enabled in full GA

| Feature | Phase 3 | Phase 4 |
|---------|---------|---------|
| Bilingual legal Q&A | Yes | Yes |
| Business guides RAG | Yes | Yes |
| Multi-turn memory | Yes (if API up) | Yes |
| Extraction / sources panel | Yes | Yes |
| Google sign-in | Optional / broken if not configured | **Configured** |
| Session history | Guest: thread only; auth: persisted | **Full** |
| User memory (`ENABLE_USER_MEMORY`) | Yes if PG up | Yes |
| Rate limiting | Default 60/min | Tune via `RATE_LIMIT_PER_MINUTE` |
| Query audit + feedback | Backend ready | Enable review workflow ([`docs/governance_runbook.md`](docs/governance_runbook.md)) |
| Arabic LLM routing (ALLaM) | Depends on LLM host | Configure `LLM_BASE_URL_AR` if needed |

---

### 4.7 Observability and quality gates

| Item | Action |
|------|--------|
| Health monitoring | Uptime check on `/health` (UptimeRobot free, or Render health) |
| Deep readiness | Weekly cron on `/ready` — alert if qdrant/embed/pg fail |
| Metrics | Scrape `/metrics` (Prometheus optional per [`agentic_rag_production_roadmap.md`](docs/agentic_rag_production_roadmap.md)) |
| Cloud smoke CI | Weekly GitHub Action: 5 golden queries against prod URL |
| Journey regression | Full 104-case suite stays **local/CI against staging**; weekly prod subset only |
| SLO tracking | p95 from cloud smoke logs vs [`docs/slos.md`](docs/slos.md) (guides 8s, tax 15s, heavy 25s — aspirational; track trend) |
| Audit export | Monthly `scripts/export_audit_monthly.py` |

---

### 4.8 Security and governance

| Item | Action |
|------|--------|
| Secrets | All in Render/Vercel/Neon UI — never in git |
| CORS | `CORS_ORIGINS` = production Vercel + custom domain only |
| HTTPS | Enforced by Vercel + Render |
| Session tokens | Rotate `SESSION_SECRET` if compromised |
| Legal | Terms + privacy page; source attribution in UI; no `data/raw` PDFs in public repo |
| Tenant ACL | Defer until multi-org needed ([`docs/governance/tenant_onboarding.md`](docs/governance/tenant_onboarding.md)) |

---

### 4.9 Phase 4 cost estimate (minimum viable GA)

| Service | Monthly |
|---------|---------|
| Vercel Hobby | $0 |
| Render Starter (API) | ~$7 |
| Neon free | $0 |
| Qdrant Cloud free | $0 |
| Oracle Free embed VM | $0 |
| Groq LLM (moderate traffic) | $0–15 |
| Custom domain (optional) | ~$1/mo amortized |
| **Total minimum** | **~$7–25/mo** |

Upgrade path if traffic grows: Neon Pro, Qdrant paid, Render Pro, dedicated LLM budget.

---

### 4.10 Phase 4 exit gate (GA launch checklist)

All must pass before calling it **production**:

- [ ] `/ready` green with **Mac off** (embed + LLM + PG + Qdrant)
- [ ] Google sign-in works on production URL; session history loads
- [ ] Guest and authenticated multi-turn (mem_t1→t2) pass on **cloud**
- [ ] EN + AR query each return grounded answers with sources
- [ ] No cold-start timeout on first query after 30 min idle
- [ ] Legal disclaimer visible in UI
- [ ] Uptime monitor configured
- [ ] Weekly cloud smoke scheduled
- [ ] `.env` / secrets not in repository

---

## Phase exit gates (summary)

```mermaid
flowchart TB
  G1[Phase1: health ready tier0 UI]
  G2[Phase2: prod image prod frontend]
  G3[Phase3: Vercel Render smoke multiturn]
  G4[Phase4: auth embed always-on GA checklist]
  G1 --> G2 --> G3 --> G4
```

| Gate | Required before next phase |
|------|---------------------------|
| **1 → 2** | `/ready` green; 2 queries OK |
| **2 → 3** | Prod Docker image SSE 200; `npm run build` works |
| **3 → 4** | Cloud smoke passes; stakeholder sign-off on demo |
| **4 done** | GA checklist above — **full end-user solution** |

---

## Phase 3 vs Phase 4 — what end users experience

| | Phase 3 demo | Phase 4 GA |
|--|--------------|------------|
| Can open URL and ask questions | Yes | Yes |
| Works when your Mac is off | **No** (if tunnel embed) | **Yes** |
| First query after idle | Slow (cold start) | Fast |
| Google login + saved sessions | Unconfigured / flaky | Works |
| Suitable for public launch | No | **Yes** |
| Monthly cost | ~$0 | ~$7–25 |

---

## Deferred: Option C (GPU VM)

Only if Groq Arabic quality is insufficient or p95 SLOs cannot be met with hosted LLM:

- `docker-compose.prod.yml` + vLLM on GPU (~$50–200+/mo)
- Keeps LLM + embed on same box

---

## Recommended next action

Start **Phase 1** (~1 hr). After Phase 3 succeeds, budget **1–2 days** for Phase 4 (embed VM + OAuth + Render upgrade + monitoring).

When ready to execute, say **"execute Phase 1"** and we walk through the checklists step by step.
