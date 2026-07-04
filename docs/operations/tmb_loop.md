# Test–Measure–Build (TMB) loop

Automated quality loop for Syrian Legal AI: **measure** gates, **diagnose** failures into fix buckets, optionally **build** config-only patches, then re-measure.

Offline Tier 0 alone always looks green (mock fusion). Optimize **live** metrics (Tier 1+) and journey (Tier 2).

## Quick start

```bash
# Tier 0 — PR smoke (seconds)
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 0

# Tier 1 — live retrieval (needs Qdrant + embed)
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 1

# Tier 2 — journey E2E (full stack; local Ollama: P95_ENFORCE=0)
P95_ENFORCE=0 PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 2 --failed-only

# All measure tiers (0+1+2)
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier all

# Auto config patch (one per iteration; revert if metrics worsen)
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 1 --max-iters 3 --apply-config
```

Outputs:

| File | Contents |
|------|----------|
| `output/tmb_report.json` | Per-iteration metrics + history |
| `output/tmb_failures.json` | Classified failure manifest |

## Tiers

| Tier | What runs | When |
|------|-----------|------|
| **0** | Offline labels `--check-baseline` + `run_agent_eval.py` | Every PR / local edit |
| **1** | Live `--eval-labels --live --check-baseline` | After profile/config/ingest |
| **2** | `test_query_journey.py` + p95 + refinement checks | After planner/executor/agent |
| **3** | Live agent eval + `feedback_to_eval.py` | Weekly only |

`--tier all` = 0+1+2. `--tier weekly` = 0+1+2+3.

## Failure buckets (`tmb_diagnose.py`)

| Bucket | Meaning | Auto-build (`--apply-config`) |
|--------|---------|-------------------------------|
| `profile` | Wrong doc in top-k / customs mis-rank | Demote CUSTOMS, boost sparse / prefer TAX_EVASION |
| `data` | Expected ID absent from corpus | **needs_human** (ingest) |
| `intent` | Journey intent mismatch | **needs_human** |
| `graph` | Missing graph tool / facts | Add status pattern in `graph_triggers.yaml` |
| `refine` | Wasteful refinement rounds | Lower `max_rounds` in `refinement_policies.yaml` |
| `human` | Answer quality / empty body | Trusted-fact stub only (still needs curation) |

Auto-build **never** edits Python — only:

- `config/retrieval_profiles.yaml`
- `config/graph_triggers.yaml`
- `config/refinement_policies.yaml`
- `config/trusted_facts.json`

Patches are backed up as `*.tmb.bak` and **reverted** if the metric score does not improve.

## Promote baselines (manual only)

After a **verified** live improvement (not a flaky Ollama run):

```bash
# Only when live recall_at_5 increased (or within −2% with better ndcg / fewer hard-neg fails)
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --write-baseline
```

Rules:

- Never promote a regression.
- Do not write live baseline from a single noisy local run.
- Journey p95 baseline only on stable hosted LLM CI, not local Ollama.

Offline baseline (mock fusion) is updated only when label fixtures or fusion math intentionally change:

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --write-baseline
```

## Cadence

| Cadence | Command | Who |
|---------|---------|-----|
| Every PR | `tmb_loop.py --tier 0` | CI (`journey.yml` offline steps) |
| After config / ingest | `tmb_loop.py --tier 0,1` | Dev / agent |
| After agent/planner code | `tmb_loop.py --tier all` | Dev / agent |
| Weekly | `tmb_loop.py --tier weekly` | CI (`agent-eval-weekly.yml`, `retrieval-live-eval.yml`) |
| After P0 re-embed | Tier 1 full + promote live baseline | Human |

## Prerequisite

P0 re-embed after manifest sanitize before Tier 1 is trustworthy:

```bash
python3 ingestion/etl_pipeline.py --incremental
python3 ingestion/business_guides_ingest.py
python3 ingestion/sync_laws_to_pg.py --incremental
```

## Manual loop (same steps without the script)

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --check-baseline
P95_ENFORCE=0 python3 tests/test_query_journey.py --failed-only
python3 scripts/analyze_refinement.py --results test_results.json
# patch config from live top_doc_ids vs expected, then re-run Tier 1
```

## What not to automate

- Promoting live baselines after flaky runs
- Auto-passing when expected `document_id` is missing from Qdrant
- LLM-as-judge every iteration (weekly subset only)
- New tools or multi-LLM stacks as the first fix
