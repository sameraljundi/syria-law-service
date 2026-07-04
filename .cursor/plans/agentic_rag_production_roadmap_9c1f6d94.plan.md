---
name: Agentic RAG Production Roadmap
overview: A phased roadmap to evolve the 8010 orchestrator from a strong multi-agent RAG prototype into a production-ready agentic system—building on recent efficiency wins (RAG-first PG skip, guide plan pruning, 8010 consolidation) while adding observability, hybrid retrieval, adaptive planning, self-correction, and governance.
todos:
  - id: p1-tracing
    content: Add correlation_id + per-step timing logs in main_orchestrator, executor, agent_orchestrator; extend test_results.json schema
    status: completed
  - id: p1-eval
    content: Expand golden set to 100+ cases; wire eval profile to 8010; add retrieval-id assertions and UI feedback endpoint
    status: completed
  - id: p2-adaptive-plans
    content: Implement retrieval pre-pass + light/heavy plan templates in planner.py; conditional CitationGuard skip
    status: completed
  - id: p2-rerank
    content: Port status filter + optional rerank from app/rag into tools/rag_search.py (env-gated, no torch in slim image)
    status: completed
  - id: p2-cache
    content: Add in-memory retrieval cache + FAQ synthesis cache for top normalized queries
    status: completed
  - id: p3-self-verify
    content: Implement confidence heuristic + max-1 refine loop and low-confidence refusal in guardrails
    status: completed
  - id: p3-graph-tools
    content: Register get_article_by_id, get_amendment_chain, check_law_status in TOOL_REGISTRY
    status: completed
  - id: p4-pg-sync
    content: Build ingestion/sync_laws_to_pg.py per REMINDER_AFTER_TRANSLATION.md; re-enable PG lookup when populated
    status: completed
  - id: p4-hardening
    content: Audit log, rate limits, degraded-mode fallbacks, remove Stack B from default compose
    status: completed
isProject: false
---

# Agentic RAG Production Roadmap

## Baseline (current state)

```mermaid
flowchart TB
  subgraph client [Client_5173]
    UI[SvelteKit_ar_en]
  end
  subgraph orch [Orchestrator_8010]
    Ingress[main_orchestrator_SSE]
    Handle[agent_orchestrator]
    Plan[planner]
    Exec[executor]
    Guard[guardrails]
  end
  subgraph data [Data]
    Qdrant[Qdrant_legal_guides_memories]
    PG[Postgres_users_sessions_laws_seed]
    Ollama[Ollama_LLM_embed]
  end
  UI --> Ingress --> Handle --> Plan --> Exec --> Guard
  Exec --> Qdrant
  Exec --> PG
  Exec --> Ollama
```

**Strengths (unchanged):** layered architecture, typed guardrails, 42/42 journey tests in [`test_results.json`](test_results.json), bilingual RAG, multi-agent planner/executor in [`backend/orchestrator/`](backend/orchestrator/).

**Already shipped since the analysis was written** (treat as done, not re-work):

| Item | Where |
|------|--------|
| Skip `pg_law_lookup` by default (RAG-first) | [`planner.py`](backend/orchestrator/planner.py) `_use_pg_law_lookup()` |
| Guide-only single `LegalResearchAgent` (no duplicate synthesis) | [`planner.py`](backend/orchestrator/planner.py) `LAW_LOOKUP + guide_only` |
| Memory prefetch (no `MemoryAgent` plan step) | [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py), [`memory_store.py`](backend/orchestrator/memory_store.py) |
| 8010 consolidation (auth, sessions, `conversation_messages`) | [`main_orchestrator.py`](backend/main_orchestrator.py), [`db.py`](backend/orchestrator/db.py) |
| `/ar` lang wire + sources panel with RAG snippets | [`agentStore.js`](frontend/src/lib/stores/agentStore.js), [`+page.svelte`](frontend/src/routes/[lang]/+page.svelte) |
| Citation fast-path (`patch_missing_law_refs`) | [`guardrails.py`](backend/orchestrator/guardrails.py), [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) |
| Architecture doc updated | [`final_architecture_v2.1.md`](final_architecture_v2.1.md) |

**Still open (your analysis remains valid):** high latency (23–256s), orchestrator `rag_search` is vector-only (no rerank/status filter), no tracing/metrics, no iterative self-verify loop, no graph tools, no semantic cache, static plans per intent.

**Portable assets in legacy Stack B** (not wired to 8010): [`backend/app/rag/reranker.py`](backend/app/rag/reranker.py), [`db_client.py`](backend/app/rag/db_client.py), [`query_rewrite.py`](backend/app/rag/query_rewrite.py), [`case_law.py`](backend/app/rag/case_law.py). Prefer **extracting logic into `backend/tools/`** rather than depending on `:8000`.

---

## Phase 1 — Stabilize and instrument (1–2 sprints)

**Goal:** Make latency, cost, and quality visible before more agent complexity.

### 1.1 Per-query tracing in orchestrator

- Add `correlation_id` (UUID) at [`main_orchestrator.py`](backend/main_orchestrator.py) `/api/query` entry; pass through `OrchestratorRequest.metadata`.
- In [`execute_plan()`](backend/orchestrator/executor.py) and [`handle_query()`](backend/orchestrator/agent_orchestrator.py), record per-step wall time: `tool_name`, `agent_name`, `llm_ms`, `hit_count`, `top_score`.
- Extend [`tests/test_query_journey.py`](tests/test_query_journey.py) report schema to persist `duration_ms` per step (already captures intermediate; formalize fields).
- **Optional next:** OpenTelemetry exporter or Prometheus counters (`orchestrator_query_duration_seconds{intent,lang}`) — start with structured JSON logs if OTel is too heavy for sprint 1.

### 1.2 SLO definitions and dashboards

Document targets in [`final_architecture_v2.1.md`](final_architecture_v2.1.md) or a short `docs/slos.md`:

| Intent class | p95 target |
|--------------|------------|
| Guide-only (`business_guides`) | 8s |
| Tax / law lookup | 15s |
| Investment / compliance heavy | 25s |

Aggregate from `test_results.json` nightly; fail CI if p95 regresses >20%.

### 1.3 Evaluation harness expansion

- Grow golden set from 42 → 100+ using existing categories in [`tests/test_suite.py`](tests/test_suite.py) / journey cases.
- Wire [`docker-compose.yml`](docker-compose.yml) `eval` profile (Ragas) to run against 8010 `/query` JSON (not deprecated `:8000`).
- Add retrieval judgments: for each case, assert `sources[].law_id` or top hit `canonical_id` matches expected (e.g. tax evasion → `SYR_LAW_25_2003_TAX_EVASION`).
- **UI:** thumbs up/down on answers → POST `/api/feedback` (new thin endpoint writing to Postgres).

---

## Phase 2 — Efficiency and hybrid retrieval (2–3 sprints)

**Goal:** Cut tokens and latency without sacrificing citation quality.

### 2.1 Adaptive light vs heavy plans

Extend [`planner.py`](backend/orchestrator/planner.py) with `PlanProfile = light | heavy` chosen from:

- Retrieval confidence: `top_score >= 0.65` and `len(hits) >= 3` → light
- Query signals: explicit law number / multi-part question → heavy
- Intent: `TAX_QUERY`, `LEGAL_ANALYSIS` default heavy; guide-only default light

**Light plan templates (examples):**

| Intent | Light | Heavy (current) |
|--------|-------|-----------------|
| `TAX_QUERY` | rag → OutputFormatter | rag → LegalResearch → CitationGuard → OutputFormatter |
| `LAW_LOOKUP` (legal) | rag → OutputFormatter | rag → CitationGuard → OutputFormatter |

Implementation: run **retrieval-only pre-pass** in `handle_query()` before `build_plan()` (single `rag_search` call), stash hits on `Plan`, then `build_plan(intent, req, retrieval=hits)` selects template. Avoids double RAG on light paths.

### 2.2 Conditional CitationGuard

In [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py): skip CitationGuard LLM loop when `validate_final_output` passes on first try **and** `law_refs_display` non-empty (already partially done via `patch_missing_law_refs`).

On light plans, skip CitationGuard step entirely unless guardrails fail.

### 2.3 Port reranking and status filter to orchestrator

Extract from [`backend/app/rag/db_client.py`](backend/app/rag/db_client.py) + [`reranker.py`](backend/app/rag/reranker.py) into [`backend/tools/rag_search.py`](backend/tools/rag_search.py):

- Post-vector **status filter** (`in_force`, `amended`) for `sovereign_legal_nodes`
- Optional **cross-encoder rerank** on top-20 → top-5 (`RAG_ENABLE_RERANK` env, default off in Docker orchestrator image to avoid torch bloat; enable on host dev)

**Alternative (lighter):** Ollama-hosted reranker or score-only title boost (no torch in [`Dockerfile.orchestrator`](backend/Dockerfile.orchestrator)).

### 2.4 Hybrid sparse + dense retrieval

- **Phase 2a (minimal):** Postgres FTS on `laws` catalog + manifest `query_aliases` for law-number queries; merge with Qdrant hits in `rag_search` when regex detects `law N/year`.
- **Phase 2b:** BM25 sidecar (Elastic/OpenSearch) — only if FTS insufficient for Arabic morphology.

Depends on [PG sync](data/REMINDER_AFTER_TRANSLATION.md) for catalog; Qdrant remains source of article text.

### 2.5 Response length governance

In [`executor.py`](backend/orchestrator/executor.py) `OutputFormatterAgent` prompts: cap prose (`max 800 words` guides, `max 400` tax answers); move detail to expandable sources panel (already shows snippets).

### 2.6 Semantic / retrieval cache

- **L1:** In-memory LRU keyed by `normalize(query) + intent + domain` → cached Qdrant hits (TTL 1h).
- **L2:** Redis optional for multi-worker; store retrieval fingerprint + formatter output for top 20 FAQ queries (register company, banking license, etc.).

---

## Phase 3 — Agentic self-correction and graph tools (3–4 sprints)

**Goal:** Close the gap to reflective / tool-augmented RAG.

### 3.1 Confidence score and refine loop

Implement architecture sketched in archive §13 (Retrieve → Synthesize → Verify → Refine):

```mermaid
flowchart LR
  RAG[rag_search] --> Synth[LegalResearchAgent]
  Synth --> Verify[VerifyAgent_or_heuristic]
  Verify -->|low_confidence| Refine[refined_query]
  Refine --> RAG
  Verify -->|ok| Format[OutputFormatter]
```

- **Heuristic confidence** (no extra LLM): `avg_top3_score`, `refs_count`, `unsupported_claim_ratio` from guardrail violations.
- **Max 1 refine iteration** by default (`MAX_REFINE_ROUNDS=1`).
- Low confidence → explicit refusal envelope: `"confidence": "low", "warnings": ["insufficient_sources"]` in [`guardrails.py`](backend/orchestrator/guardrails.py).

### 3.2 Graph-style legal tools

Register in [`executor.py`](backend/orchestrator/executor.py) `TOOL_REGISTRY`:

| Tool | Data source | Purpose |
|------|-------------|---------|
| `get_article_by_id` | Qdrant filter `document_id` + `article_number` | Precise article fetch |
| `get_amendment_chain` | Payload `amended_by`, `supersedes` | Status-aware answers |
| `check_law_status` | Qdrant payload `status` | Filter repealed/suspended |
| `search_case_law` | Port from [`case_law.py`](backend/app/rag/case_law.py) | Optional, labor/criminal |

`LawGraphAgent` becomes useful **after** [`ingestion/sync_laws_to_pg.py`](data/REMINDER_AFTER_TRANSLATION.md) + these tools—not for empty PG seed.

### 3.3 Dynamic plan extension (limited)

Allow executor to append one specialist step when synthesis JSON includes `"needs_tools": ["get_amendment_chain"]` — avoid full autonomous replanning in v1; use structured agent output flags instead.

### 3.4 Learning loop (lightweight)

- Log low-confidence queries + retrieval misses to `query_feedback` table.
- Weekly batch: top failed queries → manual alias additions in `legislation_master.json` `query_aliases` → incremental re-ingest.

---

## Phase 4 — Production hardening and governance (ongoing)

### 4.1 Data plane completion

Execute [`data/REMINDER_AFTER_TRANSLATION.md`](data/REMINDER_AFTER_TRANSLATION.md): translation → incremental ETL → `sync_laws_to_pg.py` → re-enable `ENABLE_PG_LAW_LOOKUP`.

### 4.2 Security and compliance

- JWT auth already on 8010; add **document-level ACL** filters in `rag_search` when internal guides exist.
- Audit log: `query_audit` table (user_id, query hash, source doc IDs, timestamp).

### 4.3 Resilience

- Degraded mode: if Qdrant down → PG FTS + static FAQ; if Ollama down → queue or 503 with retry-after.
- Health: extend [`/ready`](backend/main_orchestrator.py) to check Ollama embed + PG pool.

### 4.4 Cost and scale

- Rate limit per `user_id` in middleware.
- Model routing: `fast=True` for ImpactCheck/verify; ALLaM only when `lang=ar`; consider smaller Qwen for EN-only formatter.
- Turn off `--reload` in Docker prod; reduce `watchfiles` noise.

### 4.5 Deprecate Stack B

- Archive `backend/app/agents/graph.py` after porting needed RAG pieces.
- Remove `backend` service from default `docker-compose` profile.

---

## Recommended execution order

```mermaid
gantt
  title Implementation priority
  dateFormat YYYY-MM-DD
  section Phase1
  Tracing_and_SLOs           :p1a, 2026-07-03, 14d
  Eval_expansion             :p1b, 2026-07-03, 14d
  section Phase2
  Adaptive_plans             :p2a, after p1a, 21d
  Rerank_in_rag_search       :p2b, after p1a, 14d
  Retrieval_cache            :p2c, after p2a, 14d
  section Phase3
  Self_verify_loop           :p3a, after p2a, 28d
  Graph_tools                :p3b, after p2b, 21d
  section Phase4
  PG_sync_and_governance     :p4a, after p2a, 28d
```

**Highest ROI next 2 weeks:** Phase 1 tracing + Phase 2.1 adaptive plans + Phase 2.3 rerank (host-side). These attack the 23–256s latency and redundant agent calls without rewriting the whole system.

---

## Success metrics

| Metric | Current (approx) | Target |
|--------|------------------|--------|
| Journey pass rate | 42/42 | Maintain 100% |
| p95 latency (guides) | 60–100s+ | under 8s |
| p95 latency (tax/legal) | 70–175s | under 15s |
| LLM calls per guide query | 2–3 | 1–2 |
| Queries with `law_count=0` + PG step | 0 (skipped) | 0 |
| Answers with visible source snippets | Yes (new) | 100% when hits exist |
| Low-confidence explicit refusal | No | Yes when score below threshold |
