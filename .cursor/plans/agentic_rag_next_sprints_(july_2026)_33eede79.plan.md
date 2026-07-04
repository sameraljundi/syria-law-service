---
name: Agentic RAG next sprints (July 2026)
overview: ""
todos:
  - id: sprint-a-profiles
    content: "Sprint A: query-class retrieval profiles + fusion weights + 200–300 labeled queries"
    status: completed
  - id: sprint-c-eval
    content: "Sprint C: multi-dim agent eval harness (+ optional LLM-as-judge weekly)"
    status: completed
  - id: sprint-b-agentic
    content: "Sprint B: agent tool policies, optional retrieval, critique/needs_retrieval fields"
    status: completed
  - id: sprint-d-routing-cache
    content: "Sprint D: model routing tiers, latency budgets, ready_envelope semantic cache"
    status: completed
  - id: sprint-e-graph-caselaw
    content: "Sprint E: case law links, richer graph_triggers, graph_facts tables in answers"
    status: completed
  - id: sprint-f-governance
    content: "Sprint F: tenant profiles, audit fields, feedback→eval loop"
    status: completed
isProject: false
---

# Agentic RAG next sprints (July 2026)

## Verdict

Agree with the advisory. Plumbing is largely done (hybrid RRF, graph, light/heavy plans, guardrails, memory, extraction UI). **Next gains are incremental and config-first**, not a rewrite.

Already partially in place (build on these, do not re-implement):

| Capability | Status |
|------------|--------|
| Hybrid RRF (Qdrant + PG/alias) | Live ([`hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py)) |
| Retrieval profiles YAML | Exists ([`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml)) — needs richer query-type classes + fusion weights |
| Status short-circuit (no RAG) | Live (status light plan) |
| Tax light + PG-first | Live (mitigates customs mis-rank) |
| Refinement budgets YAML | Exists ([`config/refinement_policies.yaml`](config/refinement_policies.yaml)) — verify `min_confidence_exit` is fully wired |
| Retrieval cache | Query+intent+domain only ([`cache.py`](backend/orchestrator/cache.py)) — not envelope fingerprint yet |
| Extraction SSE + UI panel | Live |
| Tenant access YAML | Exists — not fully driving per-tenant profiles |

```mermaid
flowchart LR
  subgraph sprintA [Sprint A]
    profiles[Query-aware profiles]
    labels[Labeled retrieval set]
  end
  subgraph sprintB [Sprint B]
    agentTools[Agent retrieval policies]
    reflect[Critique fields]
  end
  subgraph sprintC [Sprint C]
    eval[Multi-dim eval harness]
    judge[LLM-as-judge CI]
  end
  subgraph sprintD [Sprint D]
    routing[Model routing]
    semCache[Envelope semantic cache]
  end
  subgraph sprintE [Sprint E]
    caseLaw[Case law graph]
    graphUX[Graph tables in answers]
  end
  subgraph sprintF [Sprint F]
    tenant[Tenant profiles]
    feedback[Feedback to eval]
  end
  sprintA --> sprintB
  sprintA --> sprintC
  sprintB --> sprintD
  sprintC --> sprintD
  sprintA --> sprintE
  sprintC --> sprintF
```

---

## Sprint A — Query-aware retrieval (highest ROI)

**Goal:** Classify query *type*, not only intent/domain; vary fusion weights and filters.

### A1. Extend profiles

In [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml) and [`config/domain_detection.yaml`](config/domain_detection.yaml), add explicit **query classes**:

| Class | Signals | Fusion bias |
|-------|---------|-------------|
| `exact_law_article` | Law/decree/article regex, alias hit | Sparse/PG/alias dominate; tight `document_id` / law_number boost |
| `tax_rate_lookup` | Tax + rate/penalty/عقوبة | Domain `tax`; boost `TAX_EVASION` / title; demote customs/treaties |
| `status_lifecycle` | amended/in force/الوضع الحالي | Graph-first (already); optional skip dense |
| `multi_law_compliance` | obligations/requirements/AML | Balanced hybrid; broader status filters |
| `business_guide` | register/license/how-to | Guides collection; light plan |

Wire in [`hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) / [`retrieval_config.py`](backend/tools/retrieval_config.py):

- Per-profile `dense_weight` / `sparse_weight` (or RRF `k` + leg multipliers)
- Identifier-heavy: raise sparse weight; conceptual: raise dense + overview points

### A2. Labeled retrieval set (200–300 queries)

- Expand [`tests/fixtures/retrieval_labels.json`](tests/fixtures/retrieval_labels.json) (or new `tests/fixtures/retrieval_labels_v2.json`) with: query, class, expected `document_id`(s), optional article
- Cover AR/EN, tax, status, investment, guides, hard negatives (customs vs tax evasion)
- Gate: `tests/test_refinement_hybrid.py --eval-labels --check-baseline` after profile changes

### A3. Parallel legs only

Audit for sequential dense→sparse; keep legs concurrent (already the design). Treat any new sequential retrieval as a review smell.

**Exit:** Labeled recall@5 improves on identifier and tax classes; customs no longer top hit for “tax evasion” even without PG-only light path.

---

## Sprint B — Agent control over retrieval

**Goal:** Agents decide when to retrieve / reformulate / stop, not only the orchestrator.

### B1. Tool-use policies (config-driven)

Add e.g. `config/agent_tool_policies.yaml`:

- `skip_retrieval_if`: PG hit + status tools satisfied (status already plan-level; extend to agent-level for advisory)
- `reformulate_if`: dense/sparse top-doc disagreement
- `extra_round_if`: confidence low / critique flag

Consume in [`refinement_loop.py`](backend/orchestrator/refinement_loop.py) and optionally in agent prompts for LegalResearch / InvestmentAdvisor.

### B2. Optional retrieval per step

- Status: already no `rag_search` — keep
- Simple tax: allow answer from PG catalog + summary only when `summary_*` is substantive (already partially true); add small **trusted_facts** store (JSON or PG) for curated penalty blurbs when article text is thin
- Heavy paths: agent may set `needs_tools` / `needs_retrieval` (partially exists for graph) — extend to `reformulate_query`

### B3. Self-RAG-style critique (lightweight)

Extend advisor/research JSON schema with:

```json
"critique": { "grounding": "high|medium|low", "weak_spans": [], "needs_retrieval": false, "reformulated_query": null }
```

If `needs_retrieval` and budget remains, run **one** targeted retrieval for `weak_spans` / `reformulated_query` only — not full plan restart.

**Exit:** Fewer full RAG calls on status/tax; measurable drop in unnecessary refinement rounds (analyze `refinement_rounds` in `test_results.json`).

---

## Sprint C — Evaluation as first-class

**Goal:** Multi-dimensional agent eval beyond pass/fail + p95.

### C1. Eval harness dimensions

New script e.g. [`scripts/run_agent_eval.py`](scripts/run_agent_eval.py) + fixture set:

| Dimension | Measure |
|-----------|---------|
| Accuracy | Expected law IDs / curated answer keys |
| Reliability | Stable plan_profile + tool sequence for same query class |
| Tool usage | Expected tools present/absent (e.g. no customs for tax evasion) |
| Latency | p50/p95 per class |
| Cost | Tokens from `llm_metrics` / timing_summary |

Output: `output/agent_eval_report.json` + CI summary.

### C2. LLM-as-judge (optional CI job)

- Small judge prompt: clarity, completeness, grounding in cited `law_id`s
- Run on labeled subset only (cost control)
- Weekly workflow, not every PR

### C3. Refinement analytics

- Script over `test_results.json`: intents where `refinement_rounds > 0` but answer quality unchanged
- Tighten [`refinement_policies.yaml`](config/refinement_policies.yaml) or simplify plans for those intents

**Exit:** Profile/PR changes blocked if labeled retrieval or agent-eval regresses beyond threshold.

---

## Sprint D — Model routing, budgets, caching

**Goal:** Hit latency/cost targets without quality loss on light paths.

### D1. Model routing

In [`llm_client.py`](backend/orchestrator/llm_client.py):

| Path | Model tier |
|------|------------|
| Light format / status (already no LLM) | — |
| Simple advisory / short tax | `fast=True` / smaller model env `LLM_MODEL_FAST` |
| Heavy multi-law / investment | `LLM_MODEL` (default) |

### D2. Per-intent budgets

Wire `latency_budget_ms` / token caps from [`refinement_policies.yaml`](config/refinement_policies.yaml) into planner/executor: if budget nearly exhausted, force concise `ready_envelope` (summary + sources) instead of long prose.

### D3. Semantic envelope cache

Extend [`cache.py`](backend/orchestrator/cache.py):

- Key: normalize(query) + lang + fingerprint(`document_id`s + law_ids + domain + plan_profile)
- Value: `ready_envelope` / `safe_output`
- Invalidate on manifest/schema version change

**Exit:** Repeat tax/investment questions hit cache; light p50 stays sub-second; heavy advisory stays ~one LLM call.

---

## Sprint E — Graph and case law enrichment

**Goal:** From “what the law says” to “how it is applied.”

### E1. Case law collection + links

- Ingest into `case_law` (pipeline already sketched in ingest)
- Payload links: `statute_ids[]`, `article_numbers[]`, `domain`
- Planner: optional `search_case_law` when query class is compliance/analysis (partially exists)

### E2. Richer `graph_triggers.yaml`

Patterns for exempt/liable/licensed/under which laws → prepend graph steps.

### E3. Graph tables in answers

For compliance/status, render `graph_facts` as a small markdown table (status, in_force, amended_by) in light/advisor envelopes.

**Exit:** Journey cases for “how courts treat X” and status tables pass.

---

## Sprint F — Governance and UX

**Goal:** Trust and audit for high-risk legal/investment use.

### F1. Tenant-aware profiles

Use [`config/tenant_access.yaml`](config/tenant_access.yaml) to select/boost retrieval profiles and filter `access_tier` (already partially in RAG).

### F2. Audit completeness

Ensure audit rows store: `correlation_id`, `plan_profile`, hybrid stats, `graph_facts` summary, `refinement_rounds`, top law_ids (extend existing audit if fields missing).

### F3. Feedback → eval

Wire frontend 👍/👎 + optional “wrong law / incomplete” to storage; weekly job samples into labeled set / agent-eval.

Extraction trail already streams — keep as default-collapsed panel; add risk-tag for large-deal / foreign-ownership queries in audit only (not necessarily user-visible).

---

## What not to do

- Do not add more tools before query-class profiles and labels exist
- Do not run LLM-as-judge on every PR
- Do not re-introduce multi-LLM advisory stacks
- Do not block on case law before Sprint A/C (retrieval + eval pay for themselves first)

---

## Suggested order and effort

| Sprint | Focus | Effort (indicative) | Depends on |
|--------|--------|---------------------|------------|
| **A** | Query-aware profiles + 200–300 labels | 1–2 weeks | P0 re-embed (stale vectors otherwise) |
| **C** | Agent eval harness (+ optional judge) | 1 week | A labels |
| **B** | Agent retrieval policies + critique | 1–2 weeks | A profiles |
| **D** | Model routing + envelope cache | ~1 week | B/C |
| **E** | Case law graph + triggers | 2+ weeks | A |
| **F** | Tenant profiles + feedback loop | 1 week | C |

**Immediate prerequisite (from prior remaining-work list):** P0 re-embed after manifest sanitize + optional `aya:8b` guide re-translate — otherwise profile tuning optimizes dirty payloads.

---

## Docs to update when implementing

- [`final_architecture_v2.1.md`](final_architecture_v2.1.md) — agentic RAG roadmap section (link this plan)
- [`docs/operations/rag_architect_followups.md`](docs/operations/rag_architect_followups.md) — Sprint A–F checkboxes
- [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md) — query classes + fusion weights

No plan-file edits during implementation of later sprints; track work in those ops docs.
