# Operations runbook

**Start here for quality layers, TMB, query journey, and change playbooks:** [operations_manual.md](operations_manual.md)

This page is a **cadence quick-reference** (copy-paste commands). Detail lives in the manual and linked docs.

**Checklists:** [rag_architect_followups.md](rag_architect_followups.md)

## Every pull request (automated CI)

Workflow: [`.github/workflows/journey.yml`](../../.github/workflows/journey.yml)

| Step | Command / artifact | Purpose |
|------|-------------------|---------|
| TMB Tier 0 | `scripts/tmb_loop.py --tier 0` | Offline labels + agent eval smoke |
| Journey suite | `tests/test_query_journey.py` | End-to-end routing, tools, agents |
| Pass rate + p95 | `scripts/check_journey_p95.py test_results.json` | Latency and success rate gates |
| Refinement rules | `scripts/check_journey_refinement.py test_results.json` | CAT 7 graph/facts, guide limits |

On failure: download `test_results` artifact; see [operations_manual.md §4](operations_manual.md#4-query-journey-analysis).

## Weekly

1. Review failed PR journey artifacts; spot-check CAT 7 for `graph_facts` and graph tools.
2. Live retrieval (CI: `retrieval-live-eval.yml`) or locally:
   ```bash
   PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 1
   ```
3. Agent eval + feedback (CI: `agent-eval-weekly.yml`) or:
   ```bash
   PYTHONPATH=backend python3 scripts/feedback_to_eval.py
   ```
4. Alias suggestions on journey failures:
   ```bash
   python3 scripts/weekly_alias_suggestions.py
   ```
5. If pass rate drops for one category, add a focused case per [retrieval_tuning.md](../retrieval_tuning.md#failure-driven-cat-expansion).

## Monthly

1. **Audit export**
   ```bash
   python3 scripts/export_audit_monthly.py --from YYYY-MM-01 --to YYYY-MM-DD --format csv
   ```
2. **Refinement stop mining**
   ```bash
   python3 scripts/analyze_refinement_stops.py test_results.json --out exports/refinement_stops.csv
   ```
3. **PG catalog sync** (after manifest or translation updates)
   ```bash
   python3 ingestion/sync_laws_to_pg.py --incremental
   python3 ingestion/etl_pipeline.py --validate-schema
   ```
4. **Live retrieval eval** (if corpus or embeddings changed)
   ```bash
   docker compose up -d postgres qdrant orchestrator
   PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --check-baseline
   # Promote only after verified improvement:
   PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --live --write-baseline
   ```
5. Complete checklist in [audit_review.md](../governance/audit_review.md).

## On embedding or fusion changes

1. RRF sweep (offline):
   ```bash
   PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --sweep-k
   ```
2. Live labeled eval + baseline refresh (see monthly step 4).
3. Full journey locally before merge:
   ```bash
   P95_ENFORCE=0 PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 2
   ```

## Baselines

| File | Mode | When to update |
|------|------|----------------|
| [`tests/baselines/retrieval_recall.json`](../../tests/baselines/retrieval_recall.json) | Offline mock fusion | Fixture or fusion logic change |
| [`tests/baselines/retrieval_recall_live.json`](../../tests/baselines/retrieval_recall_live.json) | Live Qdrant + embed | After verified corpus/tuning win |
| [`tests/baselines/p95_latency.json`](../../tests/baselines/p95_latency.json) | Journey latency | Stable hosted LLM only |

Rules: [operations_manual.md §6](operations_manual.md#6-retrieval-and-agent-eval).

## Red flags

See [operations_manual.md §11](operations_manual.md#11-red-flags).

## Related docs

- [Operations manual](operations_manual.md) — hub
- [TMB loop](tmb_loop.md)
- [Retrieval tuning](../retrieval_tuning.md)
- [Governance audit review](../governance/audit_review.md)
- [Architecture v2.3](../../final_architecture_v2.1.md)
