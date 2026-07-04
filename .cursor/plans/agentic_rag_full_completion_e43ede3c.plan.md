---
name: Agentic RAG Full Completion
overview: Extend the completed Phase 1–4 roadmap (~65% done) with four sprints to close integration, latency, data-plane, agentic wiring, CI/SLO enforcement, and production hardening gaps—bringing the Syrian Legal AI orchestrator to full production readiness.
todos:
  - id: s1-light-paths
    content: "Sprint 1: Add skip_synthesis on light plans; executor skips LegalResearchAgent LLM; OutputFormatter reads raw hits; unit tests"
    status: completed
  - id: s1-token-tracing
    content: "Sprint 1: Return prompt/completion tokens + llm_ms from llm_client; persist in tracing and test_results.json"
    status: completed
  - id: s2-pg-sync-run
    content: "Sprint 2: Run sync_laws_to_pg --incremental, migration 003, ENABLE_PG_LAW_LOOKUP=1, verify law_count in journey tests"
    status: completed
  - id: s2-alias-resolver
    content: "Sprint 2: Create tools/alias_resolver.py from legislation_master query_aliases; wire into rag_search PG merge"
    status: completed
  - id: s2-qdrant-etl
    content: "Sprint 2: Run etl_pipeline --incremental after translation; validate expect_retrieval_id cases"
    status: completed
  - id: s3-planner-graph
    content: "Sprint 3: Add article/status/amendment detectors in planner.py; proactive graph tool steps from pre-pass hits"
    status: completed
  - id: s3-case-law
    content: "Sprint 3: Port search_case_law to tools/case_law.py; register for labor/criminal intents"
    status: completed
  - id: s3-learning-loop
    content: "Sprint 3: unsupported_claim_ratio in confidence; auto low-confidence audit; weekly_alias_suggestions.py"
    status: completed
  - id: s4-prometheus
    content: "Sprint 4: orchestrator/metrics.py + GET /metrics; optional Grafana dashboard JSON"
    status: completed
  - id: s4-ci-journey
    content: "Sprint 4: .github/workflows/journey.yml with p95 regression vs tests/baselines/p95_latency.json"
    status: completed
  - id: s4-resilience
    content: "Sprint 4: 503+Retry-After on Ollama down; static_faq.json fallback; JWT-based rate limits"
    status: completed
  - id: s4-security-archive
    content: "Sprint 4: ACL filter in rag_search; governance_runbook.md; archive stack B to archive/stack_b/"
    status: completed
isProject: false
---

# Agentic RAG — Full Completion Plan

This plan **extends** [`.cursor/plans/agentic_rag_production_roadmap_9c1f6d94.plan.md`](.cursor/plans/agentic_rag_production_roadmap_9c1f6d94.plan.md). Phase 1–4 todos are marked completed (code landed); this document covers **what remains** to reach 100% of the original roadmap intent.

## Current status (~65% complete)

### Shipped (do not re-implement)

| Area | Key files |
|------|-----------|
| Tracing (`correlation_id`, step timing) | [`backend/orchestrator/tracing.py`](backend/orchestrator/tracing.py), [`executor.py`](backend/orchestrator/executor.py) |
| Light/heavy plans + retrieval pre-pass | [`planner.py`](backend/orchestrator/planner.py), [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) |
| Status filter + optional rerank | [`tools/rag_search.py`](backend/tools/rag_search.py), [`tools/rerank.py`](backend/tools/rerank.py) |
| L1 cache + FAQ cache | [`orchestrator/cache.py`](backend/orchestrator/cache.py) |
| Confidence + refine loop (max 1) | [`guardrails.py`](backend/orchestrator/guardrails.py) |
| Graph tools registered + `needs_tools` hook | [`tools/legal_graph.py`](backend/tools/legal_graph.py), [`executor.py`](backend/orchestrator/executor.py) `_run_needs_tools()` |
| PG FTS merge (law-ref queries) | [`rag_search._pg_catalog_hits()`](backend/tools/rag_search.py) |
| Response length caps (800/400 words) | [`executor.py`](backend/orchestrator/executor.py) |
| 103 golden cases + feedback UI | [`tests/golden_cases_expanded.py`](tests/golden_cases_expanded.py), [`main_orchestrator.py`](backend/main_orchestrator.py) |
| Audit log, rate limit, `/ready` | [`db.py`](backend/orchestrator/db.py), [`main_orchestrator.py`](backend/main_orchestrator.py) |
| PG sync script | [`ingestion/sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py) |
| Stack B off default | [`docker-compose.yml`](docker-compose.yml) `legacy` profile |
| SLO doc | [`docs/slos.md`](docs/slos.md) |

### Still open (this plan)

```mermaid
flowchart TD
  subgraph sprint1 [Sprint1_Latency]
    LightPath[True_rag_to_Formatter]
    Tokens[Token_and_llm_ms_tracing]
  end
  subgraph sprint2 [Sprint2_DataPlane]
    PGRun[Execute_PG_sync]
    Aliases[Manifest_alias_resolver]
    ETL[Incremental_Qdrant_ETL]
  end
  subgraph sprint3 [Sprint3_Agentic]
    PlannerTools[Graph_tools_in_planner]
    CaseLaw[search_case_law_port]
    Learning[Miss_logging_and_aliases]
  end
  subgraph sprint4 [Sprint4_Prod]
    CI[GitHub_Actions_journey_p95]
    Metrics[Prometheus_metrics]
    Resilience[503_FAQ_ACL_K8s_prep]
  end
  LightPath --> CI
  PGRun --> Aliases
  Aliases --> PlannerTools
  PlannerTools --> CI
  Tokens --> Metrics
```

---

## Definition of done

| Metric | Target |
|--------|--------|
| Journey pass rate | 103/103 runnable cases |
| p95 latency — guides | under 8s |
| p95 latency — tax/law | under 15s |
| p95 latency — investment/compliance | under 25s |
| Light guide query LLM calls | 1–2 |
| PG `laws` rows | ~2,300 (manifest sync) |
| CI | Journey + p95 regression gate on `main` |
| Graph tools | Used on article/status/amendment queries |
| Observability | `/metrics` + token counts in traces |

---

## Sprint 1 — True light paths and latency (Week 1–2)

**Problem:** Light plans in [`planner.py`](backend/orchestrator/planner.py) still attach `LegalResearchAgent` to the `rag_search` step (`_rag_step()` line 119–123). They skip `CitationGuard` but **not** the synthesis LLM—so latency SLOs are unlikely to be met.

### Tasks

1. **Add `skip_synthesis: true`** on light `rag_search` step payloads in `planner.py` for `TAX_QUERY`, `LAW_LOOKUP`, and guide paths when `plan_profile == "light"`.
2. **Executor change:** In [`execute_plan()`](backend/orchestrator/executor.py), when `skip_synthesis` is set, skip `_agent_dispatch(LegalResearchAgent)` after `rag_search`; pass `retrieval_context` + `law_refs_display` into step context only.
3. **OutputFormatter:** Ensure [`_dispatch_output_formatter()`](backend/orchestrator/executor.py) synthesizes from raw hits when no prior `agent_result.sections` exist (already has `retrieval_context` injection path—verify and test).
4. **Token/LLM tracing:** Extend [`llm_client.py`](backend/orchestrator/llm_client.py) to return `prompt_tokens`, `completion_tokens`, `latency_ms`; record in [`tracing.py`](backend/orchestrator/tracing.py) and [`test_query_journey.py`](tests/test_query_journey.py) journey schema.

**Acceptance:** Unit test proves light `TAX_QUERY` executes 0 `LegalResearchAgent` LLM calls; guide query ≤2 LLM calls total.

---

## Sprint 2 — Data plane and hybrid retrieval (Week 2–3)

**Problem:** [`sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py) exists but PG still has ~10 seed rows; hybrid FTS in [`rag_search`](backend/tools/rag_search.py) calls [`search_laws()`](backend/tools/pg_law_lookup.py) without manifest `query_aliases`.

### Tasks

1. **Ops runbook** (document in [`data/REMINDER_AFTER_TRANSLATION.md`](data/REMINDER_AFTER_TRANSLATION.md)):
   - `python3 ingestion/etl_pipeline.py --incremental`
   - `python3 ingestion/sync_laws_to_pg.py --incremental`
   - Verify row count ≈ manifest `total_documents`
   - Set `ENABLE_PG_LAW_LOOKUP=1` in orchestrator env
2. **Migration:** Add [`migrations/003_canonical_id.sql`](migrations/) if prod should not rely on runtime `ALTER TABLE` in [`db.init_db()`](backend/orchestrator/db.py).
3. **New `tools/alias_resolver.py`:** Load [`legislation_master.json`](data/legislation_master.json) `query_aliases` → `canonical_id`; call from `_pg_catalog_hits()` before PG search; optionally ingest aliases during PG sync.
4. **Re-run journey tests** with `expect_retrieval_id` cases (tax 25, investment 18).

**Acceptance:** `law_count > 0` for law-ref queries; top hit contains expected `SYR_LAW_*` prefix.

---

## Sprint 3 — Agentic wiring and learning loop (Week 3–5)

**Problem:** Graph tools are in `TOOL_REGISTRY` and [`_run_needs_tools()`](backend/orchestrator/executor.py) exists, but planner does not proactively insert tool steps; `search_case_law` not ported; learning loop is manual only.

### Tasks

1. **Planner detectors** in [`planner.py`](backend/orchestrator/planner.py):
   - Article pattern (`article N`, `مادة N`) → prepend `get_article_by_id` when `document_id` known from pre-pass hits
   - Status/amendment keywords → `check_law_status` + `get_amendment_chain` before synthesis
2. **Strengthen `needs_tools` prompt** in [`executor.py`](backend/orchestrator/executor.py) `LegalResearchAgent` system prompt so amended-law queries reliably set `needs_tools`.
3. **Port `search_case_law`** from [`backend/app/rag/case_law.py`](backend/app/rag/case_law.py) → `tools/case_law.py`; register for `labor`/`criminal` intents only.
4. **Confidence:** Add `unsupported_claim_ratio` to [`compute_confidence()`](backend/orchestrator/guardrails.py) (violations / section count).
5. **Auto miss logging:** On `confidence == "low"`, insert into `query_audit` with flag or new `query_misses` table.
6. **Weekly script:** `scripts/weekly_alias_suggestions.py` — top failed queries from `test_results.json` / audit → CSV for manual `query_aliases` updates.
7. **Configurable refine:** `MAX_REFINE_ROUNDS=3` for `LEGAL_ANALYSIS` only via env override.

**Acceptance:** Journey cases for amended laws and article-specific queries show graph tool steps in `intermediate`; low-confidence queries appear in audit.

---

## Sprint 4 — Production hardening and CI (Week 5–8)

### 4.1 Observability

- New [`backend/orchestrator/metrics.py`](backend/orchestrator/metrics.py): Prometheus histograms `orchestrator_query_duration_seconds{intent,plan_profile}`, counter `orchestrator_llm_tokens_total{agent}`.
- Expose `GET /metrics` in [`main_orchestrator.py`](backend/main_orchestrator.py).
- Optional: `docs/grafana/orchestrator_dashboard.json`.

### 4.2 CI pipeline

- New [`.github/workflows/journey.yml`](.github/workflows/journey.yml):
  - `docker compose up` postgres, qdrant, orchestrator
  - `QUERY_JOURNEY_TIMEOUT=300 python3 tests/test_query_journey.py`
  - Parse `test_results.json` → p95 per category vs [`tests/baselines/p95_latency.json`](tests/baselines/p95_latency.json)
  - Fail if pass rate &lt; 100% or p95 regresses &gt; 20%

### 4.3 Resilience

- Ollama/embed failure → HTTP 503 + `Retry-After: 60` from `/query` and `/api/query` SSE.
- Qdrant down → PG FTS + static FAQ from `data/static_faq.json` (top 20 queries).
- Rate limit by JWT `user_id` when `Authorization` present ([`main_orchestrator.py`](backend/main_orchestrator.py) middleware).

### 4.4 Security

- Document-level ACL: filter `payload.access_tier` in [`_search_collection()`](backend/tools/rag_search.py) when `req.metadata.tenant_id` set.
- Governance runbook: `docs/governance_runbook.md`.

### 4.5 Deprecate Stack B fully

- Move `backend/app/` to `archive/stack_b/`; update [`final_architecture_v2.1.md`](final_architecture_v2.1.md) and [`docs/slos.md`](docs/slos.md) with CI wiring.

### 4.6 Redis L2 (optional)

- Only if running &gt;1 orchestrator replica: `REDIS_URL` in [`cache.py`](backend/orchestrator/cache.py).

---

## Execution order

| Priority | Task | Depends on |
|----------|------|------------|
| P0 | Sprint 1 — true light paths | — |
| P0 | Sprint 4.2 — CI journey gate | Sprint 1 (baseline latency) |
| P1 | Sprint 2 — PG sync + aliases | translation/ETL done |
| P1 | Sprint 3 — planner graph tools | Sprint 2 |
| P2 | Sprint 4.1 — Prometheus | Sprint 1 tokens |
| P2 | Sprint 4.3–4.5 — resilience, ACL, archive | — |
| P3 | Sprint 4.6 — Redis | multi-replica decision |

**Estimated effort:** ~20 dev-days (4–6 weeks, one engineer).

---

## Workstream ownership

- **Orchestration:** [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py), [`planner.py`](backend/orchestrator/planner.py), [`executor.py`](backend/orchestrator/executor.py), [`guardrails.py`](backend/orchestrator/guardrails.py)
- **Retrieval:** [`tools/rag_search.py`](backend/tools/rag_search.py), [`tools/alias_resolver.py`](backend/tools/alias_resolver.py) (new), Qdrant ETL
- **Data:** [`ingestion/sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py), [`data/legislation_master.json`](data/legislation_master.json)
- **Eval/CI:** [`tests/test_query_journey.py`](tests/test_query_journey.py), `.github/workflows/`
- **Platform:** [`main_orchestrator.py`](backend/main_orchestrator.py), metrics, compose, K8s (future)

---

## Risks

- Corpus gaps limit answer quality regardless of agentic loops.
- Arabic morphology may require Phase 2b BM25/Elastic after FTS tuning.
- Agentic loops must stay bounded (`MAX_REFINE_ROUNDS`, single `needs_tools` extension) to avoid runaway latency.
- PG sync on ~2,300 docs is a one-time ops task—block hybrid retrieval until complete.
