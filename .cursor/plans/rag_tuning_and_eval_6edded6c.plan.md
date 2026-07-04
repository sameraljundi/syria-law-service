---
name: RAG Tuning and Eval
overview: Phase 2 infrastructure (hybrid RRF, refinement loop, legal graph, governance) is shipped. This plan closes the loop with evaluation-driven tuning—using existing stats and traces to adjust fusion, refinement, and graph behavior, plus CI gates and architecture docs—without adding major new features.
todos:
  - id: eval-labels-rrf
    content: Add tests/fixtures/retrieval_labels.json + recall/nDCG harness in test_refinement_hybrid.py; sweep HYBRID_RRF_K; document in docs/retrieval_tuning.md
    status: completed
  - id: stats-wire-planner
    content: classify_retrieval_profile() from dense/sparse counts; wire into refinement_loop refine templates and Plan metadata
    status: completed
  - id: refine-intent-budgets
    content: Intent-specific max_rounds/latency budgets; plateau warning on no_new_hits; analyze_refinement_stops.py script
    status: completed
  - id: graph-facts-struct
    content: build_graph_facts() JSON structure; inject into LegalResearchAgent/formatter; force graph steps on status queries
    status: completed
  - id: ci-eval-gates
    content: retrieval_recall baseline + CI step; refinement_round assertions for CAT7 vs guides in check_journey script
    status: completed
  - id: tenant-config-doc
    content: config/tenant_access.yaml loader; governance cadence updates; final_architecture v2.2 hybrid+refinement+graph sections
    status: completed
isProject: false
---

# Agentic RAG — Tuning, Guardrails & Evaluation Plan

Phase 2 refinement is **implemented** ([`hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py), [`refinement_loop.py`](backend/orchestrator/refinement_loop.py), enriched [`legal_graph.py`](backend/tools/legal_graph.py), [`docs/governance/`](docs/governance/)). The gap is not more features—it is **using instrumentation to tune and prove quality**.

```mermaid
flowchart TD
  subgraph shipped [Shipped_Phase2]
    Hybrid[hybrid_search + stats]
    Refine[refinement_loop + stop_reason]
    Graph[legal_graph + GRAPH text context]
    Gov[audit tenant + scripts]
  end
  subgraph next [This_Plan]
    Eval[labeled_eval_set]
    Tune[RRF + intent budgets]
    Wire[stats drive planner/refine]
    Struct[graph_facts JSON]
    CI[refinement CI gates]
    Doc[architecture v2.2]
  end
  Hybrid --> Eval
  Eval --> Tune
  Tune --> Wire
  Graph --> Struct
  Refine --> CI
  Wire --> Doc
```

---

## 1. Hybrid retrieval — use stats, tune RRF

**Current:** [`hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) fuses dense+sparse via RRF (`HYBRID_RRF_K=60`); [`executor._rag_search`](backend/orchestrator/executor.py) exposes `dense_count`, `sparse_count`, `fused_count`. Stats are logged in journey but **not consumed** by planner or refinement.

**Actions:**

1. **Retrieval profile helper** — new `classify_retrieval_profile(dense_count, sparse_count) -> "lexical_heavy" | "semantic_heavy" | "balanced"` in [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) (thresholds env-configurable, e.g. `HYBRID_LEXICAL_SPARSE_MIN=3`, `HYBRID_SEMANTIC_DENSE_MIN=5`).

2. **Wire into refinement** — in [`refinement_loop.py`](backend/orchestrator/refinement_loop.py) `_refine_query` path:
   - `lexical_heavy` → append law numbers / article tokens from graph hits
   - `semantic_heavy` → paraphrase with titles from prior hits (existing `_refine_query` behavior)

3. **Wire into planner (light)** — pass `retrieval_profile` on `Plan` metadata from pre-pass stats; [`select_plan_profile`](backend/orchestrator/planner.py) may stay `light` for guides even when sparse is 0 (expected).

4. **RRF tuning harness** — extend [`tests/test_refinement_hybrid.py`](tests/test_refinement_hybrid.py) + new [`tests/fixtures/retrieval_labels.json`](tests/fixtures/retrieval_labels.json) (~20–30 queries with `expected_doc_ids`):
   - Compute **recall@5** and simple **nDCG@5** offline (no LLM)
   - Sweep `HYBRID_RRF_K` ∈ {30, 60, 90} and optional **weighted blend** mode (`HYBRID_FUSION=rrf|weighted`, default `rrf`)
   - Document winning values in [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md)

5. **ACL guard (verify)** — confirm RRF input lists are built **after** `access_tiers` and domain filters in `dense_search` / `sparse_search` (already true; add one unit test that mocks forbidden doc and asserts it never appears post-fusion).

**Do not:** add Elastic/BM25 until PG FTS plateaus on labeled eval.

---

## 2. Refinement loop — intent-aware budgets & plateau warnings

**Current:** [`refinement_loop.py`](backend/orchestrator/refinement_loop.py) stops on confidence gain, `max_rounds`, `no_new_hits`, `latency_budget`; `stop_reason` recorded in `intermediate`. [`should_run_refinement`](backend/orchestrator/refinement_loop.py) enables multi-round for `LEGAL_ANALYSIS`, `LAW_LOOKUP`, amended-law regex—not yet intent-specific budgets.

**Actions:**

1. **Intent-aware config** — new env map (or small dict in `refinement_loop.py`):

| Intent class | `max_rounds` | `REFINE_LATENCY_BUDGET_MS` | min confidence to exit |
|--------------|-------------|---------------------------|------------------------|
| `LEGAL_ANALYSIS`, `COMPLIANCE_CHECK` | 3 | 60s | medium |
| `LAW_LOOKUP`, amended (CAT 7) | 2 | 45s | medium |
| Guides / FAQ / light | 0–1 | 15s | high |

   Reuse existing `MAX_REFINE_ROUNDS_LEGAL_ANALYSIS`; add `REFINE_BUDGET_LEGAL_MS`, `REFINE_BUDGET_GUIDE_MS`.

2. **Plateau user signal** — when `stop_reason == "no_new_hits"`, append warning `corpus_may_lack_specific_guidance` to response `warnings` in [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) (not a refusal—transparent limitation).

3. **Trace completeness** — ensure every refinement exit path sets `stop_reason` (including early `should_run_refinement` false); add field `retrieval_profile` on each `refinement_round` record.

4. **Mining script** — `scripts/analyze_refinement_stops.py` reads `test_results.json` or exported audit → CSV of queries by `stop_reason` for monthly review.

---

## 3. Legal graph — structured facts, forced graph on status queries

**Current:** [`executor._build_graph_context`](backend/orchestrator/executor.py) appends `[GRAPH:*]` **text** into `retrieval_context`. CAT 7 has `expect_graph_tool` in journey tests.

**Actions:**

1. **`graph_facts` structure** — new `build_graph_facts(step_context) -> list[dict]` in [`backend/tools/legal_graph.py`](backend/tools/legal_graph.py) or `executor.py`:
   ```python
   {"law_id", "article", "status", "in_force", "amended_by", "source_tool"}
   ```
   Pass as `enriched["graph_facts"]` to `LegalResearchAgent` and `OutputFormatterAgent`; keep text context as fallback.

2. **Agent prompt tweak** — in [`executor.py`](backend/orchestrator/executor.py) `LegalResearchAgent` system prompt: “Treat `graph_facts` as authoritative; do not contradict status/amendment fields.”

3. **Force graph before synthesis** — in [`planner._maybe_graph_steps`](backend/orchestrator/planner.py): if `_STATUS_RE` matches and alias resolves `doc_id`, **always** prepend `check_law_status` + `get_amendment_chain` (already partial; tighten so graph runs even when pre-pass hits lack `document_id`).

4. **Graph eval** — add 3–5 labeled CAT 7 cases in `retrieval_labels.json` with `expect_graph_facts: true` and `expect_status_field`; journey assertion checks `graph_facts` or graph tool in intermediate.

---

## 4. Governance — config over code, routine cadence

**Current:** [`docs/governance/`](docs/governance/), [`export_audit_monthly.py`](scripts/export_audit_monthly.py), [`tenant_access_check.py`](scripts/tenant_access_check.py), migration `004_audit_tenant.sql`.

**Actions:**

1. **Tenant access config** — new [`config/tenant_access.yaml`](config/tenant_access.yaml) (example):
   ```yaml
   tenants:
     acme-corp:
       access_tiers: [public, acme-corp]
       allowed_domains: [commercial, investment]
   ```
   Loader in [`rag_search.access_tiers_from_metadata`](backend/tools/rag_search.py) merges explicit metadata with config defaults.

2. **Governance cadence** — add checklist section to [`docs/governance/audit_review.md`](docs/governance/audit_review.md) linking `export_audit_monthly.py`, `analyze_refinement_stops.py`, `weekly_alias_suggestions.py` as monthly runbook steps.

3. **Metrics cardinality** — document in [`docs/governance/tenant_onboarding.md`](docs/governance/tenant_onboarding.md): keep `METRICS_TENANT_LABEL=0` in prod until &lt;20 tenants; use aggregated `tenant_id=other` bucket if needed later.

---

## 5. Evaluation CI — close the loop

**Current:** [`.github/workflows/journey.yml`](.github/workflows/journey.yml) + [`check_journey_p95.py`](scripts/check_journey_p95.py); journey logs `refinement_rounds` and hybrid stats.

**Actions:**

1. **Labeled retrieval eval in CI** — new job step (fast, no LLM):
   ```bash
   PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels
   ```
   Fail if recall@5 drops &gt;10% vs [`tests/baselines/retrieval_recall.json`](tests/baselines/retrieval_recall.json).

2. **Refinement CI assertions** in [`check_journey_p95.py`](scripts/check_journey_p95.py) or new `scripts/check_journey_refinement.py`:
   - CAT 7 cases: at least one graph tool **or** `refinement_rounds` present when confidence was low
   - CAT 3/4 guide cases: `refinement_rounds` length ≤ 1
   - FAQ/edge: `refinement_rounds` empty

3. **Failure-driven CAT expansion** — when p95 regresses for a category, add one focused case to [`test_query_journey.py`](tests/test_query_journey.py) with `expect_graph_tool` or `expect_retrieval_id` as appropriate (document process in `docs/retrieval_tuning.md`).

---

## 6. Architecture documentation v2.2

**Gap:** [`final_architecture_v2.1.md`](final_architecture_v2.1.md) still describes seed PG (~10 rows) and does not document hybrid RRF, refinement loop, or graph facts.

**Actions:**

- Add section **“Retrieval v2”**: hybrid dense+sparse RRF diagram, stats fields, env knobs
- Add section **“Agentic refinement”**: loop phases, stop reasons, intent budgets
- Add section **“Legal graph”**: tools, `graph_facts`, CAT 7 expectations
- Update system diagram retrieval box to reference `hybrid_retrieval.py` not inline `rag_search` only
- Bump doc title to **v2.2** (new file or in-place version bump—prefer updating existing file header)

---

## Execution order

| Week | Focus | Deliverable |
|------|-------|-------------|
| 1 | Labeled eval + RRF sweep | `retrieval_labels.json`, recall/nDCG harness, `retrieval_tuning.md` |
| 1 | Stats → refinement/planner | `classify_retrieval_profile`, wired refine templates |
| 2 | Intent budgets + plateau warnings | env tables, `analyze_refinement_stops.py` |
| 2 | `graph_facts` + planner force-graph | structured injection + prompt |
| 3 | CI gates + tenant YAML | baselines, journey refinement checks |
| 3 | Architecture v2.2 | doc update |

**Estimated effort:** 8–10 dev-days (tuning-heavy, low architectural risk).

---

## Definition of done

| Metric | Target |
|--------|--------|
| Labeled retrieval eval | ≥25 queries; recall@5 baseline committed |
| RRF `k` | Chosen via eval (documented) |
| Refinement | Intent-specific budgets; 100% stop_reason coverage |
| Graph | `graph_facts` in synthesis payload; CAT 7 graph rate ≥80% |
| CI | Retrieval recall gate + refinement round rules on `main` |
| Docs | `final_architecture` v2.2 reflects implemented stack |

---

## Explicitly out of scope

- Elastic/OpenSearch BM25
- Redis L2 cache
- New agent types or corpus ingest features
- Physical `backend/app/` archive move (ops cleanup only)
