---
name: Auto test–measure–build loop for Syrian Legal AI
overview: ""
todos:
  - id: tmb-script
    content: "Add scripts/tmb_loop.py: tiered measure, failure manifest, optional config-only apply/revert"
    status: completed
  - id: tmb-diagnose
    content: Classify live/journey failures into buckets (profile, data, intent, graph, refine, human)
    status: completed
  - id: tmb-ci
    content: "Document cadence: Tier0 PR, Tier1 post-config, Tier2 post-agent, Tier3 weekly; wire live into weekly CI only"
    status: completed
  - id: tmb-docs
    content: Add docs/operations/tmb_loop.md with commands and promote-baseline rules
    status: completed
isProject: false
---

# Auto test–measure–build loop for Syrian Legal AI

## Why your current commands always pass

What you ran is **Tier 0 (offline smoke)** only:

| Command | What it actually measures |
|---------|---------------------------|
| `--eval-labels --check-baseline` (no `--live`) | Mock dense/sparse lists + fusion weights — mocks are built to pass |
| `run_agent_eval.py` (no `--live`) | Profile class resolution only — no Qdrant, no LLM, no answers |

Live baseline already shows the real gap: [`tests/baselines/retrieval_recall_live.json`](tests/baselines/retrieval_recall_live.json) has **recall@5 ≈ 0.73**, not 1.0. The loop must optimize **live** metrics, using offline only as a fast regression guard on fusion math.

```mermaid
flowchart TB
  subgraph tier0 [Tier0_PR_smoke_seconds]
    offlineLabels[offline_labels]
    offlineAgent[offline_agent_eval]
  end
  subgraph tier1 [Tier1_live_retrieval_minutes]
    liveLabels[live_hybrid_search]
    liveBaseline[check_live_baseline]
  end
  subgraph tier2 [Tier2_journey_E2E_tens_of_min]
    journey[test_query_journey]
    p95[check_journey_p95]
    refine[check_journey_refinement]
    analyze[analyze_refinement]
  end
  subgraph tier3 [Tier3_weekly_prod_signal]
    feedback[feedback_to_eval]
    judge[optional_LLM_judge]
  end
  tier0 --> tier1
  tier1 --> tier2
  tier2 --> tier3
  tier1 -->|fail_classes| build[config_or_label_patch]
  tier2 -->|fail_cases| build
  tier3 -->|curated_labels| build
  build --> tier0
```

---

## Loop design (measure → diagnose → build → re-measure)

### 1. Measure (ordered, fail-fast)

```bash
# Tier 0 — always on PR / every local edit (seconds)
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --check-baseline
PYTHONPATH=backend python3 scripts/run_agent_eval.py --min-accuracy 0.8

# Tier 1 — after profile/config/ingest changes (needs Qdrant + embed)
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --check-baseline

# Tier 2 — after planner/executor/agent changes (full stack)
P95_ENFORCE=0 python3 tests/test_query_journey.py          # local Ollama
# or P95_ENFORCE=1 in CI with hosted LLM
python3 scripts/check_journey_p95.py test_results.json
python3 scripts/check_journey_refinement.py test_results.json
python3 scripts/analyze_refinement.py --results test_results.json

# Tier 3 — weekly
PYTHONPATH=backend python3 scripts/run_agent_eval.py --live
PYTHONPATH=backend python3 scripts/feedback_to_eval.py
# optional: --judge on a small subset only
```

**Prerequisite:** P0 re-embed (sanitized manifests) before Tier 1 is trustworthy — otherwise you tune against dirty payloads.

### 2. Diagnose (classify failures into fix buckets)

Do **not** treat all failures the same. Map each failure to one build action:

| Failure signature | Likely cause | Safe auto-build action |
|-------------------|--------------|------------------------|
| Live recall miss, wrong `document_id` in top-5 | Profile / fusion / demote patterns | Edit [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml) weights or `demote_doc_patterns` |
| Live miss, expected ID absent from corpus | Data / ingest | Flag for human; do **not** auto-pass |
| Journey fail: wrong intent | Intent router | Config/keywords only if pattern-based; else human |
| Journey fail: wrong law, tools OK | Light answer / trusted facts / PG summary | Add [`config/trusted_facts.json`](config/trusted_facts.json) entry or label |
| Journey fail: missing graph tool | [`config/graph_triggers.yaml`](config/graph_triggers.yaml) patterns | Add pattern |
| `refinement_rounds > 0` but answer unchanged | Wasteful refine | Tighten [`config/refinement_policies.yaml`](config/refinement_policies.yaml) |
| Latency p95 regression | Plan shape / cache | Prefer light plan or envelope cache — not model hacks |

Emit a single **failure manifest** (e.g. `output/tmb_failures.json`) with: `tier`, `case_id`, `query_class`, `bucket`, `evidence` (top_doc_ids, tools, plan_profile).

### 3. Build (config-first only in the auto loop)

Auto-apply **only** changes that are reversible and config-scoped:

- YAML: retrieval profiles, graph triggers, refinement policies, agent tool policies, trusted facts
- Labels: append hard-negative or missing cases to [`tests/fixtures/retrieval_labels_v2.json`](tests/fixtures/retrieval_labels_v2.json) / agent eval fixtures
- **Never** auto-edit orchestrator Python in the loop (that is a human/agent coding step)

After a config patch: re-run Tier 0 → Tier 1 (and Tier 2 if the change touches plans/agents). If metrics improve within thresholds, keep; else revert the patch (git checkout of that config file).

### 4. Promote baselines (only on intentional wins)

```bash
# After a verified live improvement:
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --write-baseline
# Journey latency baseline only when infra is stable (hosted LLM), not local Ollama noise
```

Gate rule: `--write-baseline` only when `recall_at_5` **increases** (or stays within −2% with better ndcg / fewer hard-neg failures). Never promote a regression.

---

## Concrete harness to add (one script)

Add [`scripts/tmb_loop.py`](scripts/tmb_loop.py) as the orchestrator (thin wrapper, no new framework):

```text
tmb_loop.py --tier 0|1|2|all [--max-iters 3] [--apply-config] [--failed-only]
```

Behavior:

1. Run measure for requested tier(s); write `output/tmb_report.json` (merge of label report, agent report, journey summary).
2. If all gates pass → exit 0.
3. If fail → write `output/tmb_failures.json` with bucket classification.
4. If `--apply-config`: apply **one** safe patch per iteration (e.g. add demote pattern for customs when tax_rate_lookup hard-neg fails live), re-measure, keep or revert.
5. Stop when: gates pass, `--max-iters` hit, or failure bucket is `needs_human` (missing corpus ID, LLM quality).

Reuse existing pieces — do not reimplement:

- Labels: [`tests/test_refinement_hybrid.py`](tests/test_refinement_hybrid.py)
- Agent: [`scripts/run_agent_eval.py`](scripts/run_agent_eval.py)
- Journey: [`tests/test_query_journey.py`](tests/test_query_journey.py) (`--failed-only` already exists)
- Gates: [`scripts/check_journey_p95.py`](scripts/check_journey_p95.py), [`scripts/analyze_refinement.py`](scripts/analyze_refinement.py)
- Feedback: [`scripts/feedback_to_eval.py`](scripts/feedback_to_eval.py)

---

## Cadence (who runs what)

| Cadence | Tier | Who | Goal |
|---------|------|-----|------|
| Every PR / local edit | 0 | CI + pre-push | Fusion/profile math never regresses |
| After config or ingest | 0+1 | Dev / agent loop | Live recall by class |
| After agent/planner code | 0+1+2 | Dev / agent loop | Journey pass + refinement waste |
| Weekly | 1+2+3 | CI schedule | Live agent eval, feedback candidates, optional judge |
| After P0 re-embed | 1 full + write live baseline | Human | Reset live floor |

Wire Tier 0 into PR (already partly in [`journey.yml`](.github/workflows/journey.yml)). Move **live** labels into [`retrieval-live-eval.yml`](.github/workflows/retrieval-live-eval.yml) / weekly agent workflow — not every PR (cost/time).

---

## Success metrics for the loop itself

Track in `output/tmb_report.json` over iterations:

- Live `recall_by_class` (especially `tax_rate_lookup`, `exact_law_article`)
- Journey pass rate and per-CAT failures
- `wasteful_rate` from `analyze_refinement.py`
- Latency p50/p95 only when `P95_ENFORCE=1` (CI/hosted)
- Count of auto-applied config patches that stuck vs reverted

Stop condition for an agent session: Tier 1 live recall does not regress vs baseline, Tier 2 pass rate 100% (or only `needs_human` failures left), Tier 0 still green.

---

## What not to automate

- Promoting live baselines after a flaky Ollama run
- Auto-passing when expected `document_id` is missing from Qdrant (data bug)
- LLM-as-judge on every iteration (weekly subset only)
- Multi-LLM advisory stacks or new tools as the first fix (config/labels first, per plan)

---

## Immediate next step for you (manual loop today)

Before building `tmb_loop.py`, run one real measure cycle:

```bash
# 1) P0 if not done
python3 ingestion/etl_pipeline.py --incremental
python3 ingestion/sync_laws_to_pg.py --incremental

# 2) Live signal (this is the number to improve)
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --check-baseline

# 3) Journey signal
P95_ENFORCE=0 python3 tests/test_query_journey.py --failed-only
python3 scripts/analyze_refinement.py --results test_results.json
```

Use live failures (top_doc_ids vs expected) to patch profiles/trusted_facts, then re-run Tier 1. That is the TMB loop by hand; `tmb_loop.py` only automates the same steps.
