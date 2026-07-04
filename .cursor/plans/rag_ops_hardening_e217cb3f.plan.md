---
name: RAG Ops Hardening
overview: "Close the remaining operational gaps: split offline vs live retrieval baselines, harden CAT 7 graph-facts assertions and journey telemetry, and formalize a monthly runbook—without new architecture or CI dependency on Ollama."
todos:
  - id: dual-baseline
    content: Split offline/live baselines; add --write-baseline and per-case live failure report in test_refinement_hybrid.py
    status: completed
  - id: graph-facts-journey
    content: Add expect_graph_facts to test_query_journey.py; echo metadata in API response; stricter CAT 7 check in check_journey_refinement.py
    status: completed
  - id: journey-telemetry
    content: Enrich build_journey_trace refinement_rounds + graph_facts/hybrid_stats; extend analyze_refinement_stops.py CSV
    status: completed
  - id: ops-runbook
    content: Create docs/operations/runbook.md and cross-link from retrieval_tuning.md, audit_review.md, architecture v2.2
    status: completed
isProject: false
---

# RAG Operational Hardening Plan

Phase 2 tuning is shipped. This plan addresses the four small gaps identified after completion: **live eval baselines**, **graph_facts journey assertions**, **richer journey telemetry**, and **documented ops cadence**. No new subsystems; incremental hardening only.

```mermaid
flowchart LR
  subgraph ci [CI_on_every_PR]
    OfflineEval[offline_fusion_eval]
    Journey[journey_suite]
    RefineCheck[check_journey_refinement]
  end
  subgraph monthly [Monthly_manual]
    LiveEval[live_retrieval_eval]
    StopMine[analyze_refinement_stops]
    AuditExport[export_audit_monthly]
  end
  OfflineEval --> Journey --> RefineCheck
  LiveEval --> LiveBaseline[retrieval_recall_live.json]
  Journey --> StopMine
```

---

## 1. Dual-baseline retrieval eval

**Problem:** [`tests/baselines/retrieval_recall.json`](tests/baselines/retrieval_recall.json) reflects offline mock fusion (recall@5 = 1.0). Live corpus metrics are unmeasured and `--check-baseline` would be meaningless against mocks.

**Changes:**

| File | Change |
|------|--------|
| [`tests/baselines/retrieval_recall.json`](tests/baselines/retrieval_recall.json) | Rename conceptually to **offline** baseline; add `"mode": "offline"` field |
| `tests/baselines/retrieval_recall_live.json` | New file; populated after first manual live run |
| [`tests/test_refinement_hybrid.py`](tests/test_refinement_hybrid.py) | `--check-baseline` picks baseline by mode (`offline` default, `--live` → live file); `--write-baseline` flag to commit new metrics after intentional tuning |
| [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md) | Document two baselines, refresh procedure, when to update each |

**CI (unchanged):** [`.github/workflows/journey.yml`](.github/workflows/journey.yml) keeps offline-only:

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --check-baseline
```

**Manual live run (monthly / after corpus or embedding change):**

```bash
# stack up: docker compose up -d postgres qdrant orchestrator (+ Ollama on host)
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --check-baseline --write-baseline
```

**Harness tweak:** In `run_eval_labels`, when `--live`, print per-case recall failures (case `id` + top-5 doc IDs) to stdout for alias/corpus triage.

---

## 2. Graph facts journey assertions (CAT 7)

**Current:** [`tests/test_query_journey.py`](tests/test_query_journey.py) supports `expect_graph_tool` (warns if graph tools missing). [`build_graph_facts()`](backend/tools/legal_graph.py) exists but is not asserted in journey output. Four CAT 7 cases in [`retrieval_labels.json`](tests/fixtures/retrieval_labels.json) have `expect_graph_tool` but not `expect_graph_facts`.

**Changes:**

1. **New kwarg** `expect_graph_facts: bool` on `TestCase` / `query()`:
   - Reconstruct facts from response `intermediate` using `build_graph_facts(intermediate)` (import with `PYTHONPATH=backend` or inline helper mirroring the same logic).
   - Pass if `len(facts) >= 1` and at least one fact has non-null `status` or `in_force` is not None.
   - Fail (not warn) when `expect_graph_facts=True` and check fails.

2. **Enable on CAT 7 cases** that already have `expect_graph_tool`:
   - `inv18_amended`, `civil_code_1949`, `inv10_status_ar`
   - Add `labor_amended` case to journey if missing (already in labels fixture).

3. **Journey trace:** In `build_journey_trace()`, add:
   ```python
   journey["graph_facts"] = build_graph_facts(response.get("intermediate") or [])
   journey["retrieval_profile"] = (response.get("metadata") or {}).get("retrieval_profile")
   journey["hybrid_stats"] = (response.get("metadata") or {}).get("hybrid_stats")
   ```

4. **[`scripts/check_journey_refinement.py`](scripts/check_journey_refinement.py):** For CAT 7, require `graph_facts` non-empty **or** graph tool in executed steps (stricter than today’s low-confidence-only rule).

5. **API surface (small):** In [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) final response dict, echo `retrieval_profile` and `hybrid_stats` from `req.metadata` so journey tests don’t need to infer from intermediate only.

---

## 3. Journey telemetry for mining scripts

**Problem:** [`analyze_refinement_stops.py`](scripts/analyze_refinement_stops.py) reads `refinement_rounds` but journey JSON omits `retrieval_profile` on rounds (only partial fields copied in `build_journey_trace` lines 398–408).

**Changes:**

- Extend `journey["refinement_rounds"]` to include `retrieval_profile`, `dense_count`, `sparse_count` from intermediate `refinement_round` steps.
- Extend `analyze_refinement_stops.py` CSV columns: `category`, `graph_facts_count`, `retrieval_profile` (from journey root).
- Add one example invocation to [`docs/governance/audit_review.md`](docs/governance/audit_review.md) (already lists the script; add sample output path).

---

## 4. Plan.metadata verification (no code change)

[`planner.build_plan`](backend/orchestrator/planner.py) already copies pre-pass metadata:

```388:388:backend/orchestrator/planner.py
        metadata=dict(req.metadata or {}),
```

Pre-pass sets `retrieval_profile` on `req.metadata` before `build_plan` in [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) (line 408). **No planner refactor needed**—only document in [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md) that `Plan.metadata["retrieval_profile"]` is populated when hybrid pre-pass succeeds.

---

## 5. Operations runbook

Create [`docs/operations/runbook.md`](docs/operations/runbook.md) consolidating:

| Cadence | Actions |
|---------|---------|
| Every PR | CI: journey + offline eval + p95 + refinement rules |
| Weekly | Review journey artifact on failed PRs; spot-check CAT 7 graph_facts |
| Monthly | `export_audit_monthly.py` → `analyze_refinement_stops.py` → live eval if corpus changed → alias suggestions |
| On embedding/fusion change | `--sweep-k`, live eval, commit `retrieval_recall_live.json` via `--write-baseline` |

Link from [`final_architecture_v2.1.md`](final_architecture_v2.1.md) governance section and [`docs/governance/audit_review.md`](docs/governance/audit_review.md).

---

## Execution order

| Step | Effort | Deliverable |
|------|--------|-------------|
| 1 | ~2h | Dual baseline files + `--write-baseline` + per-case live failure report |
| 2 | ~3h | `expect_graph_facts`, journey telemetry, API metadata echo, stricter CAT 7 CI check |
| 3 | ~1h | Refinement round fields in journey JSON + mining script columns |
| 4 | ~1h | `docs/operations/runbook.md` + doc cross-links |

**Total:** ~1 dev-day.

---

## Definition of done

- Offline CI baseline unchanged and passing; live baseline file exists with documented refresh procedure
- CAT 7 journey cases fail on missing `graph_facts` when `expect_graph_facts=True`
- `test_results.json` includes `graph_facts`, `retrieval_profile`, `hybrid_stats`, full `refinement_rounds`
- `check_journey_refinement.py` enforces graph_facts OR graph tool for all CAT 7 results
- Monthly runbook documented; live eval remains manual (per your choice)

## Out of scope

- GitHub scheduled/nightly live eval (Ollama not in CI)
- Planner branching on `retrieval_profile` (not needed yet)
- Elastic/BM25 or new retrieval features
