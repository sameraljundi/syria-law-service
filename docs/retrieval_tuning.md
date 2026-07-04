# Retrieval tuning guide

## Hybrid fusion

| Env | Default | Purpose |
|-----|---------|---------|
| `HYBRID_RRF_K` | 60 | RRF constant (try 30, 60, 90) |
| `HYBRID_FUSION` | `rrf` | `rrf` or `weighted` |
| `HYBRID_WEIGHTED_ALPHA` | 0.5 | Dense weight when `weighted` |
| `HYBRID_LEXICAL_SPARSE_MIN` | 3 | `lexical_heavy` threshold |
| `HYBRID_SEMANTIC_DENSE_MIN` | 5 | `semantic_heavy` threshold |

## Eval harness

### Offline (mock rank lists — CI default)

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --check-baseline
```

Baseline: [`tests/baselines/retrieval_recall.json`](../tests/baselines/retrieval_recall.json) (`mode: offline`). CI fails if recall@5 drops more than 10%.

### Live (Qdrant + Ollama — manual/monthly)

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --check-baseline
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --write-baseline
```

Baseline: [`tests/baselines/retrieval_recall_live.json`](../tests/baselines/retrieval_recall_live.json) (`mode: live`). Populate with `--write-baseline` after first successful live run. Live failures print per-case `id`, `expected`, and `top_doc_ids` to stderr.

### RRF sweep

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --sweep-k
```


## Query classes (Sprint A)

Profiles in [`config/retrieval_profiles.yaml`](../../config/retrieval_profiles.yaml) classify **query type**, not only intent/domain:

| Class | Fusion bias | Notes |
|-------|-------------|-------|
| `exact_law_article` | sparse 0.75 | Law/decree/article regex |
| `tax_rate_lookup` | sparse 0.65 | Demote customs; prefer TAX_EVASION |
| `status_lifecycle` | sparse 0.70 + graph | Status/amendment patterns |
| `multi_law_compliance` | balanced | AML / obligations |
| `business_guide` | dense 0.70 | Guides collection |

Per-profile `dense_weight` / `sparse_weight` are applied as RRF leg multipliers in `fuse_ranklists()`.

Labeled set: [`tests/fixtures/retrieval_labels_v2.json`](../../tests/fixtures/retrieval_labels_v2.json) (~250 cases). Gate:

```bash
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --check-baseline
```

## Agent eval (Sprint C)

```bash
PYTHONPATH=backend python3 scripts/run_agent_eval.py
PYTHONPATH=backend python3 scripts/run_agent_eval.py --live
PYTHONPATH=backend python3 scripts/analyze_refinement.py --results test_results.json
```

Report: `output/agent_eval_report.json`. Optional weekly LLM-as-judge: `--judge` (not every PR).

## Test–measure–build loop

Orchestrator: [`scripts/tmb_loop.py`](../scripts/tmb_loop.py). Detail: [`tmb_loop.md`](tmb_loop.md). **Full ops hub:** [`operations_manual.md`](operations_manual.md).

```bash
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 0          # PR smoke
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 1          # live labels
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier all --apply-config --max-iters 3
```

## Config-driven ingestion

Canonical field roles: [`config/legal_node_schema.yaml`](../../config/legal_node_schema.yaml)

| Config | Purpose |
|--------|---------|
| `legal_node_schema.yaml` | VECTOR / FILTER / CTX / CITE / PG columns |
| `retrieval_profiles.yaml` | Query-class filters, boosts, fusion weights |
| `agent_tool_policies.yaml` | Skip/reformulate/extra-round retrieval policies |
| `trusted_facts.json` | Curated thin-article tax/status blurbs |
| `refinement_policies.yaml` | Refinement round budgets |
| `graph_triggers.yaml` | Status/amendment graph tool patterns |
| `domain_detection.yaml` | Query domain keyword routing (planner, refinement) |
| `tenant_access.yaml` | Tenant ACL |

Validate manifest coverage:

```bash
python ingestion/etl_pipeline.py --validate-schema
PYTHONPATH=backend python3 tests/test_schema_config.py
```

## Retrieval profile wiring

- `classify_retrieval_profile(dense_count, sparse_count)` drives refinement query templates.
- Pre-pass sets `req.metadata["retrieval_profile"]`; [`planner.build_plan`](../../backend/orchestrator/planner.py) copies it to `Plan.metadata`.
- Qdrant filters resolved from [`config/retrieval_profiles.yaml`](../../config/retrieval_profiles.yaml) via `resolve_profile()`.
- `payload_boost_fields` (e.g. `status`, `instrument_type`) apply enum score bumps via `apply_payload_boosts()` after RRF fusion.
- Query domain keywords: [`config/domain_detection.yaml`](../../config/domain_detection.yaml) via `detect_domain()`.
- PG law lookup: set `ENABLE_PG_LAW_LOOKUP=1` after `sync_laws_to_pg.py --incremental`; planner also auto-enables for law-number queries.
- API response echoes `retrieval_profile` and `hybrid_stats` for journey telemetry.
- `lexical_heavy`: append law numbers / article tokens from prior hits.
- `semantic_heavy`: paraphrase with titles (default `_refine_query`).

## Failure-driven CAT expansion

When `check_journey_p95.py` reports a category regression:

1. Add one focused case to `tests/test_query_journey.py` with `expect_retrieval_id`, `expect_graph_tool`, or `expect_graph_facts`.
2. Add a matching row to `tests/fixtures/retrieval_labels_v2.json` if retrieval-related.
3. Re-run eval; update offline baseline when mocks change; update live baseline only after intentional corpus/fusion improvement.

## ACL

Dense and sparse legs apply `access_tiers` and domain filters **before** fusion. RRF never re-introduces filtered documents.

## Operations

**Hub:** [operations/operations_manual.md](operations/operations_manual.md) — TMB tiers, query journey, change playbooks, CI vs manual.

See also [operations/runbook.md](operations/runbook.md) for weekly/monthly cadence and [operations/tmb_loop.md](operations/tmb_loop.md) for TMB detail.
