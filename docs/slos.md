# Orchestrator query latency SLOs (p95 targets)

| Intent class | p95 target |
|--------------|------------|
| Guide-only (`business_guides`) | 8s |
| Tax / law lookup | 15s |
| Investment / compliance heavy | 25s |

## Measurement

- Source: `test_results.json` from `tests/test_query_journey.py` (`client_response.elapsed_ms` and per-step `duration_ms`).
- Nightly aggregation: compute p95 per category; fail CI if p95 regresses more than 20% vs baseline.

## Tracing fields

Each `/query` response includes:

- `correlation_id` — UUID for log correlation
- `timing_summary` — `{ total_ms, steps: [{ step_id, tool_name, agent_name, duration_ms, hit_count, top_score }] }`
- `plan_profile` — `light` | `heavy`
- `confidence` — `high` | `medium` | `low`

## Related

- `backend/orchestrator/tracing.py`
- `backend/orchestrator/refinement_loop.py` — bounded Retrieve→Synthesize→Verify→Refine
- `backend/tools/hybrid_retrieval.py` — dense + PG FTS RRF + rerank
- `backend/main_orchestrator.py` (`query_audit` table)
- `tests/test_query_journey.py`
- `docs/governance/` — tenant onboarding, audit review, incident playbooks
