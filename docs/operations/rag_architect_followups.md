# RAG Architect — Post-Implementation Follow-Ups

Code from the RAG Architect advisory and Sprint 1–2 work is in tree. Status as of **2026-07-04**.

## Done

- [x] Manifest parses / schema validate (post-translation)
- [x] Incremental ETL re-embed (full catalog run; ~33k Qdrant points)
- [x] Live retrieval baseline populated (`tests/baselines/retrieval_recall_live.json`)
- [x] PG catalog sync (`sync_laws_to_pg.py --incremental`, ~2,395 laws)
- [x] `ENABLE_PG_LAW_LOOKUP=1` compose default
- [x] CAT 25 journey anchors; latency plan-shape (light/heavy, tool-only graph, single advisor)
- [x] Manifest CJK + parliament footer sanitize (`scripts/sanitize_manifest_cjk.py`, `tools/text_clean.py`)
- [x] CI workflows include ingest steps (`journey.yml`, `retrieval-live-eval.yml`)

## Immediate (data freshness after sanitize)

- [ ] **Re-embed** so Qdrant/PG match sanitized manifests:
  ```bash
  python3 ingestion/etl_pipeline.py --incremental
  python3 ingestion/business_guides_ingest.py
  python3 ingestion/sync_laws_to_pg.py --incremental
  ```
- [ ] **Re-translate business guides** with `aya:8b` (not `qwen2.5:7b`), then ingest:
  ```bash
  FORCE_RETRANSLATE=1 OLLAMA_MODEL=aya:8b python3 data/translate_biz_manifest.py
  ```

## Quality / tuning

- [ ] Tax evasion article depth (penalty text, not publication-only art. 21)
- [ ] Retrieval profile boosts for tax vs customs after re-embed
- [ ] Full `test_query_journey.py` after P0; `P95_ENFORCE=0` on local Ollama if needed
- [ ] Optional RRF sweep: `PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --sweep-k`

## Content scale

- [ ] Parliament AR→EN sidecars (~1,877 PDFs)
- [ ] Nine SYRIA.LAW laws missing from parliament corpus
- [ ] Enrichment pipelines: CJK-reject on write (not only one-time sanitize)

## CI / production

- [ ] Confirm weekly live-eval and journey workflows on GitHub Actions runners
- [ ] Production deploy playbook: [`production_hosting.md`](production_hosting.md)
- [ ] Optional Prometheus scrape for retrieval metrics


## Agentic RAG sprints (July 2026) — implemented

- [x] **Sprint A** — Query-class profiles + fusion weights + `retrieval_labels_v2.json` (~247 cases)
- [x] **Sprint B** — `agent_tool_policies.yaml`, critique/`needs_retrieval`, trusted facts, targeted re-retrieval
- [x] **Sprint C** — `scripts/run_agent_eval.py`, `analyze_refinement.py`, optional `--judge`
- [x] **Sprint D** — `LLM_MODEL_FAST`, latency budget concise envelope, ready_envelope semantic cache
- [x] **Sprint E** — Case-law statute links, richer `graph_triggers.yaml`, graph_facts markdown tables
- [x] **Sprint F** — Tenant profiles, audit fields, feedback→eval (`feedback_to_eval.py`)

Ops gates / TMB loop:

```bash
# Tier 0 PR smoke
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 0
# Live retrieval (after stack + P0 re-embed)
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 1
# Full measure + optional config auto-patch
PYTHONPATH=backend python3 scripts/tmb_loop.py --tier all --max-iters 3 --apply-config
```

See [`operations_manual.md`](operations_manual.md) for TMB tiers, query journey, change playbooks, and CI cadence. Detail: [`tmb_loop.md`](tmb_loop.md).

## Still out of scope (future)

- Faithfulness / citation-accuracy eval (RAGAS-style)
- Embedding model A/B on domain data
- Token streaming (envelope semantic cache is live)

## Quick health check

```bash
PYTHONPATH=backend python3 tests/test_schema_config.py
python3 ingestion/etl_pipeline.py --validate-schema
python3 scripts/sanitize_manifest_cjk.py --dry-run
python3 scripts/validate_retrieval_ids.py
```
