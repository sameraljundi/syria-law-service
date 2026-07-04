---
name: Agentic RAG Refinement
overview: Phase 2 deepens the shipped orchestrator (light paths, hybrid PG merge, graph tools, CI/metrics) with a bounded multi-iteration agentic loop, a dedicated hybrid retrieval module, richer legal-graph precision, and formal enterprise governance—without redesigning the core architecture.
todos:
  - id: ws2-hybrid-module
    content: Extract backend/tools/hybrid_retrieval.py (dense+PG FTS RRF+rerank); delegate from rag_search; wire all call sites
    status: completed
  - id: ws1-refinement-loop
    content: Add refinement_loop.py with bounded Retrieve→Synthesize→Verify→Refine; integrate in agent_orchestrator with stop conditions and tracing
    status: completed
  - id: ws3-graph-depth
    content: Enrich legal_graph (recursive amendment chain, PG status fallback, alias doc_id); inject graph context in executor; extend planner CAT7 detection
    status: completed
  - id: ws4-governance
    content: Add docs/governance/* policies, audit export + tenant smoke scripts, optional audit tenant_id column and metrics label
    status: completed
  - id: ws-tests-eval
    content: Unit tests for refinement loop + hybrid fusion; journey assertions for CAT7 graph tools and refinement_round in test_results.json
    status: completed
isProject: false
---

# Agentic RAG — Phase 2 Refinement Plan

The [Full Completion Plan](.cursor/plans/agentic_rag_full_completion_e43ede3c.plan.md) is largely landed. This plan covers **iterative refinement** only—no fundamental redesign.

## Current baseline (do not re-implement)

| Area | Status | Key files |
|------|--------|-----------|
| Light paths + token tracing | Shipped | [`planner.py`](backend/orchestrator/planner.py), [`executor.py`](backend/orchestrator/executor.py), [`llm_client.py`](backend/orchestrator/llm_client.py) |
| PG + alias hybrid merge | Shipped (inline) | [`rag_search.py`](backend/tools/rag_search.py), [`alias_resolver.py`](backend/tools/alias_resolver.py) |
| Refine on low confidence | Partial (1 round default; 3 for `LEGAL_ANALYSIS`) | [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) L430–451 |
| Citation self-correction | Separate loop | [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) L486+ |
| Graph tools + planner hooks | Shipped (basic) | [`legal_graph.py`](backend/tools/legal_graph.py), [`planner._maybe_graph_steps`](backend/orchestrator/planner.py) |
| Governance primitives | Shipped (minimal) | [`governance_runbook.md`](docs/governance_runbook.md), ACL in `rag_search`, `query_misses` |

```mermaid
flowchart LR
  subgraph today [Today]
    PrePass[retrieval_pre_pass]
    Plan[build_plan]
    Exec[execute_plan]
    Conf[compute_confidence]
    Refine[refine_if_low]
    Guard[citation_guard]
    PrePass --> Plan --> Exec --> Conf
    Conf -->|low| Refine --> Exec
    Exec --> Guard
  end
  subgraph target [Phase2_Target]
    Loop[RefinementLoop]
    Hybrid[hybrid_retrieval]
    Graph[legal_graph_enriched]
    Gov[governance_policies]
    Hybrid --> Loop
    Graph --> Loop
    Loop --> Gov
  end
  today --> target
```

---

## Workstream 1 — Bounded multi-iteration self-correction loop

**Gap:** Confidence (`unsupported_claim_ratio`) and refine exist, but Retrieve → Synthesize → Verify → Refine is split across two ad-hoc loops with weak stop conditions and limited tracing.

**Approach:** Introduce a single orchestration primitive in [`backend/orchestrator/refinement_loop.py`](backend/orchestrator/refinement_loop.py) (new) called from [`handle_query`](backend/orchestrator/agent_orchestrator.py):

1. **Unified loop state** per iteration: `{ round, query, retrieval_hits, intermediate, output, confidence, violations }`.
2. **Phases per round:**
   - **Retrieve** — `hybrid_retrieval.search()` (Workstream 2)
   - **Synthesize** — `execute_plan()` (existing)
   - **Verify** — `compute_confidence()` + `validate_final_output()` (existing guardrails)
   - **Refine** — `_refine_query()` + optional query expansion from graph tool gaps
3. **Stop conditions (all required):**
   - Confidence improved to `medium`/`high`, or
   - `round >= max_rounds` (`MAX_REFINE_ROUNDS`, `MAX_REFINE_ROUNDS_LEGAL_ANALYSIS=3`), or
   - No new retrieval hits vs prior round (dedupe by `document_id`), or
   - Cumulative `timing_summary.total_ms` exceeds `REFINE_LATENCY_BUDGET_MS` (new env, default 45s)
4. **Tracing:** Append `refinement_round` records to `intermediate` and [`tracing.py`](backend/orchestrator/tracing.py); expose in [`test_query_journey.py`](tests/test_query_journey.py) journey schema.
5. **Scope:** Enable multi-round for `LEGAL_ANALYSIS`, `LAW_LOOKUP`, and amended-law intents (CAT 7); keep guide/light paths at 0–1 round.

**Acceptance:**
- Unit test: simulated low-confidence query runs ≤3 rounds and stops on confidence gain or hit plateau.
- Journey: CAT 7 cases (`inv18_amended`, `civil_code_1949`) show `refinement_round` steps when confidence starts low.

---

## Workstream 2 — Dedicated hybrid retrieval service

**Gap:** Dense + PG FTS + rerank live inside [`rag_search.search()`](backend/tools/rag_search.py) and only merge PG for law-ref paths; not a reusable pipeline for pre-pass, executor, and refine loop.

**Approach:** Extract [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py):

```python
# Conceptual API
def hybrid_search(
    query, *, domain, access_tiers, limit,
    force_collections=None,
) -> HybridResult:
    dense = dense_search(...)      # Qdrant vector
    sparse = sparse_search(...)    # PG FTS + alias_resolver canonical boost
    fused = reciprocal_rank_fusion(dense, sparse, k=60)
    return rerank_hits(query, fused, top_k=limit)
```

1. **Move** `_pg_catalog_hits`, `_merge_hits`, rerank invocation from `rag_search.py` into `hybrid_retrieval.py`.
2. **Thin wrapper:** `rag_search.search()` delegates to `hybrid_search()` (backward compatible).
3. **Call sites:** Wire uniformly through [`_retrieval_pre_pass`](backend/orchestrator/agent_orchestrator.py), [`executor._rag_search`](backend/orchestrator/executor.py), and refinement loop.
4. **Fusion:** Start with **RRF** (no new infra); keep `RAG_HYBRID_FTS` env gate for sparse leg.
5. **Future hook:** Document Elastic/BM25 extension point in module docstring (out of scope unless PG FTS plateaus).

**Acceptance:**
- All intents use same hybrid path (verify via journey `tool_result` metadata: `dense_count`, `sparse_count`, `fused_count`).
- Law-ref queries still surface `SYR_LAW_*` in top hits when PG sync complete.

---

## Workstream 3 — Legal graph tool depth

**Gap:** [`legal_graph.py`](backend/tools/legal_graph.py) does single-scroll lookups; amendment chain does not walk `amended_by` recursively; graph results are not consistently injected into synthesis context.

**Approach:**

1. **`get_amendment_chain`:** BFS/depth-limited (max 5) walk of `amended_by` / `supersedes` payloads; dedupe by `document_id`.
2. **`check_law_status`:** PG fallback via [`get_law_by_id`](backend/tools/pg_law_lookup.py) when Qdrant returns 0 hits.
3. **`get_article_by_id`:** Resolve `document_id` via [`alias_resolver`](backend/tools/alias_resolver.py) when missing from pre-pass hits.
4. **Executor context injection:** In [`executor.py`](backend/orchestrator/executor.py), when graph tool steps precede `rag_search`/synthesis, merge graph `hits`/`chain`/`status` into `retrieval_context` passed to `OutputFormatterAgent` and `LegalResearchAgent`.
5. **Planner tuning:** Extend [`_maybe_graph_steps`](backend/orchestrator/planner.py) to fire on CAT 7 patterns even when pre-pass `doc_id` is empty but alias resolves.
6. **Eval:** Add journey assertions (optional flag `expect_graph_tool`) for CAT 7 cases.

**Acceptance:**
- `inv18_amended` intermediate includes `check_law_status` or `get_amendment_chain`.
- Amendment chain returns >1 node when corpus has linked amendments.

---

## Workstream 4 — Enterprise governance formalization

**Gap:** [`governance_runbook.md`](docs/governance_runbook.md) is a single page; ACL is Qdrant `access_tier` only; no audit export, tenant onboarding, or structured incident playbooks.

**Approach:**

1. **Policy docs** (new `docs/governance/`):
   - `tenant_onboarding.md` — `metadata.tenant_id`, `access_tiers`, collection scope
   - `audit_review.md` — monthly `query_audit` / `query_misses` / `query_feedback` export checklist
   - `incident_playbooks.md` — expand runbook: Qdrant down, Ollama 503, PG stale, rate-limit spike
2. **Scripts:**
   - `scripts/export_audit_monthly.py` — CSV/JSON export by date range
   - `scripts/tenant_access_check.py` — smoke test retrieval with `tenant_id` filter
3. **Runtime:**
   - Log `tenant_id` + `access_tiers` in [`insert_query_audit`](backend/orchestrator/db.py) (migration `004_audit_tenant.sql` if column missing)
   - Prometheus label `tenant_id` on `orchestrator_query_duration_seconds` (optional, env-gated for cardinality)
4. **Architecture docs:** Update [`docs/slos.md`](docs/slos.md) and [`final_architecture_v2.1.md`](final_architecture_v2.1.md) with refinement loop + hybrid retrieval diagram.

**Acceptance:**
- Audit export script runs against local Postgres.
- Tenant smoke script proves filtered hits differ from unfiltered when internal-tier docs exist.

---

## Execution order and effort

| Priority | Workstream | Depends on | Est. |
|----------|------------|------------|------|
| P0 | WS2 Hybrid retrieval module | — | 3d |
| P0 | WS1 Refinement loop | WS2 | 4d |
| P1 | WS3 Graph tool depth | WS2 (alias in graph) | 3d |
| P1 | WS4 Governance formalization | — (parallel) | 2d |
| P2 | Journey + unit tests for all WS | WS1–3 | 2d |

**Total:** ~14 dev-days (2–3 weeks).

---

## Out of scope (explicit)

- Moving `backend/app/` physically to `archive/stack_b/` (deprecation docs exist; physical move is ops cleanup)
- Redis L2 cache (`REDIS_URL`) — only if multi-replica deployment decided
- Elastic/OpenSearch BM25 — document hook only; implement after PG FTS tuning
- Re-running PG sync / ETL — ops task, not code

---

## Definition of done (Phase 2)

| Metric | Target |
|--------|--------|
| Refinement loop | Bounded ≤3 rounds with explicit stop reasons in trace |
| Hybrid retrieval | Single module; all RAG paths use dense+sparse+rerank |
| Graph tools on CAT 7 | ≥80% cases show graph step in `intermediate` |
| Governance | 3 policy docs + 2 scripts + audit tenant column |
| Regression | Existing journey CI green; no p95 regression >20% |
