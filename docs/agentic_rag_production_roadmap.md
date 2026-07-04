# Agentic RAG Production Roadmap (Syrian Legal AI)

This document describes how the Syrian Legal AI RAG system evolves from a strong multi-agent prototype into a production-ready, agentic architecture with guardrails, evaluation, and observability. It complements the implementation plan in `.cursor/plans/agentic_rag_production_roadmap_9c1f6d94.plan.md` and latency SLOs in [`slos.md`](slos.md).

---

## 1. Current State

- **Bilingual Syrian legal + business-guide RAG** over Qdrant (`sovereign_legal_nodes`, `business_guides`) and Postgres (users, sessions, laws catalog).
- **8010 orchestrator** with planner → executor → guardrails: `LawGraphAgent`, `LegalResearchAgent`, `CitationGuardAgent`, `OutputFormatterAgent`, and investment specialists.
- **Typed guardrails** and envelopes for legal vs investment outputs; citation fast-path via `patch_missing_law_refs`.
- **Test suite:** 100+ golden journey cases (42 core + expanded categories); target 100% pass rate with retrieval-id anchors (e.g. tax evasion → `SYR_LAW_25`).
- **Recently shipped (Phase 1–4 baseline):**
  - Per-query `correlation_id` and `timing_summary` (`backend/orchestrator/tracing.py`)
  - Adaptive **light / heavy** plans with retrieval pre-pass (`planner.py`, `agent_orchestrator.py`)
  - Status filter + optional rerank in `tools/rag_search.py` (`RAG_ENABLE_RERANK`)
  - Postgres FTS hybrid merge for law-number queries (`RAG_HYBRID_FTS`)
  - In-memory retrieval + FAQ synthesis cache (`orchestrator/cache.py`)
  - Confidence heuristic + max-1 refine loop; low-confidence refusal envelope (`guardrails.py`)
  - Graph tools: `get_article_by_id`, `get_amendment_chain`, `check_law_status` (`tools/legal_graph.py`)
  - Audit log (`query_audit`), UI feedback (`/api/feedback`), rate limiting, `/ready` health checks
  - `ingestion/sync_laws_to_pg.py` for catalog sync; Stack B (`:8000`) moved to `legacy` compose profile

**Pain points still in flight:**

| Area | Status |
|------|--------|
| p95 latency (guides 60–100s+, legal 70–175s) | SLO targets 8–25s; light plans + cache attack this |
| BM25 / Elastic sidecar for Arabic morphology | Phase 2b — only if FTS insufficient |
| Full multi-tenant ACL on internal guides | Phase 4.2 |
| Kubernetes / autoscaling | Phase 4.4 — post-staging |

---

## 2. Goals and Non-Goals

### Goals (next 3–6 months)

- Reduce **p95 latency** for legal/business queries toward **8–15s** (guides vs tax/legal).
- Operate an **agentic self-correction loop** (retrieve → synthesize → verify → refine, max 1 round).
- Deliver **hybrid retrieval** (dense Qdrant + Postgres FTS) with law/article targeting and status awareness.
- Establish **production monitoring, evaluation, and governance** (tracing, SLOs, audit, feedback).
- Prepare for **safe multi-tenant** deployments (document ACL, per-org filters).

### Non-Goals (for now)

- Full case-law reasoning or outcome prediction.
- Open-domain, non-Syrian legal coverage.
- Complex workflow automation beyond legal/investment guidance.
- Unbounded autonomous replanning (v1 uses structured `needs_tools` flags, max one dynamic tool step).

---

## 3. Roadmap Phases

### Phase 1 — Instrumentation & Baseline (Weeks 1–3)

**Objectives:** Make the system observable; lock behavior with regression tests.

| Task | Owner | Status |
|------|-------|--------|
| `correlation_id` + structured step timing logs | Backend | Done |
| Extend golden set 42 → 100+ | ML/Platform | Done |
| SLO definitions (`docs/slos.md`) | Platform | Done |
| `/api/feedback` + `query_audit` | Backend | Done |
| Eval profile wired to 8010 (`docker-compose` `eval`) | ML/Platform | Done |
| Prometheus/Grafana (optional) | Platform | Open |

**Deliverables:** CI journey suite on main; nightly p95 aggregation from `test_results.json` (fail if >20% regression).

---

### Phase 2 — Efficiency & Hybrid Retrieval (Weeks 4–7)

**Objectives:** Cut latency and unnecessary agent calls; improve retrieval precision.

| Task | Owner | Status |
|------|-------|--------|
| Light vs heavy plan templates | Backend | Done |
| Retrieval pre-pass + conditional CitationGuard skip | Backend | Done |
| Status filter + optional rerank in orchestrator RAG | Data/IR | Done |
| Postgres FTS merge for law-number queries | Data/IR | Done |
| Response length caps (800 guide / 400 tax) | Backend | Done |
| In-memory retrieval + FAQ cache | Backend | Done |
| BM25 sidecar (if FTS insufficient) | Data/IR | Planned |

**Deliverables:** Measurable drop in LLM calls per guide query; hybrid `rag_search` as default path.

---

### Phase 3 — Agentic Self-Correction & Legal Tools (Weeks 8–12)

**Objectives:** Reflective loop and graph-like tools over the corpus.

| Task | Owner | Status |
|------|-------|--------|
| Confidence heuristic + refine loop (`MAX_REFINE_ROUNDS=1`) | Backend | Done |
| Low-confidence refusal envelope | Backend | Done |
| `get_article_by_id`, `get_amendment_chain`, `check_law_status` | Data/IR | Done |
| Dynamic tool step via `needs_tools` (max 1) | Backend | Done |
| `query_feedback` learning loop → manifest aliases | Data/IR | Ongoing |
| `search_case_law` (optional) | Data/IR | Planned |

**Deliverables:** Status-aware citations; bounded agentic iteration without runaway cost.

---

### Phase 4 — Governance, Security & Scaling (Weeks 13–18)

**Objectives:** Safe external production; multi-org readiness.

| Task | Owner | Status |
|------|-------|--------|
| `sync_laws_to_pg.py` + re-enable `ENABLE_PG_LAW_LOOKUP` when populated | Data/IR | Script done; run after translation ETL |
| Document-level ACL in `rag_search` | Platform/Compliance | Planned |
| Rate limiting, degraded PG fallback | Backend | Done |
| `/ready` (Qdrant, Ollama embed, Postgres) | Backend | Done |
| Deprecate Stack B default compose profile | Platform | Done (`legacy` profile) |
| K8s staging + production pipeline | Platform | Planned |

**Deliverables:** Security/governance runbook; staging promotion with audit trail.

---

## 4. Workstreams & Ownership

| Workstream | Owner | Key paths |
|------------|-------|-----------|
| **Orchestration & agents** | Backend | `agent_orchestrator.py`, `planner.py`, `executor.py`, `guardrails.py`, `llm_client.py` |
| **Retrieval & corpus** | Data/IR | `tools/rag_search.py`, `collection_router.py`, Qdrant ingest, `sync_laws_to_pg.py` |
| **Evaluation & monitoring** | ML/Platform | `tests/test_query_journey.py`, `golden_cases_expanded.py`, `docs/slos.md`, CI |
| **Security & governance** | Platform/Compliance | `query_audit`, `query_feedback`, JWT auth, future tenant ACL |

---

## 5. Risks & Open Questions

- **Corpus gaps** — Missing decrees or outdated texts limit answer quality regardless of retrieval tuning.
- **Hybrid retrieval ops** — FTS + vector merge needs tuning per domain; Arabic morphology may require BM25 sidecar.
- **Agentic loops** — Must stay bounded (`MAX_REFINE_ROUNDS`, single `needs_tools` step) to avoid latency/cost spikes.
- **Conflicting sources** — Syrian legal interpretation ambiguity; system should surface warnings and multiple citations rather than false certainty.
- **PG catalog scale** — Full `legislation_master.json` sync unlocks `pg_law_lookup` and richer graph tools; until then Qdrant remains source of article text.

---

## Success Metrics

| Metric | Baseline (approx) | Target |
|--------|-------------------|--------|
| Journey pass rate | 42/42 → 100+ cases | Maintain 100% |
| p95 latency (guides) | 60–100s+ | < 8s |
| p95 latency (tax/legal) | 70–175s | < 15s |
| LLM calls per guide query | 2–3 | 1–2 |
| Answers with source snippets | Yes | 100% when hits exist |
| Low-confidence explicit refusal | No → Yes | When score below threshold |

---

## Architecture (8010)

```mermaid
flowchart TB
  subgraph client [Client :5173]
    UI[SvelteKit ar/en]
  end
  subgraph orch [Orchestrator :8010]
    Ingress[main_orchestrator]
    Handle[agent_orchestrator]
    Plan[planner light/heavy]
    Exec[executor]
    Guard[guardrails]
  end
  subgraph data [Data plane]
    Qdrant[Qdrant legal + guides]
    PG[Postgres users laws audit]
    Ollama[Ollama LLM embed]
  end
  UI --> Ingress --> Handle --> Plan --> Exec --> Guard
  Handle -->|retrieval pre-pass| Qdrant
  Exec --> Qdrant
  Exec --> PG
  Exec --> Ollama
```
