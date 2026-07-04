---
name: Sprint 1 Config Wiring
overview: "Execute Sprint 1 now: all config-driven orchestrator work not blocked by article translation. Defer full re-embed quality, live baseline, and EN journey tuning to Sprint 2 after translation completes."
todos:
  - id: s1-schema-domain
    content: Add domain_detection.yaml, domain_config.py, schema_config helpers (vector_body, guides, validation)
    status: completed
  - id: s1-orchestrator
    content: Wire min_confidence_exit, graph_fields, force_graph_on_status, detect_domain from config
    status: completed
  - id: s1-ingestion
    content: ETL build_vector_body + schema validation; business_guides schema ingest; case_law/official stubs
    status: completed
  - id: s1-retrieval-tests
    content: apply_payload_boosts, extend unit tests, update architecture/retrieval docs
    status: completed
  - id: s1-ops
    content: PG migrate/sync, ENABLE_PG_LAW_LOOKUP=1, validate-schema, partial incremental re-embed
    status: completed
  - id: s2-post-translation
    content: "DEFERRED: full re-embed, live baseline, weekly CI gate, EN journey tuning"
    status: cancelled
isProject: false
---

# Sprint 1 Now / Sprint 2 After Translation

**Confirmed directive:** Do everything **not blocked by translation** now; remaining work runs after translation finishes.

Full plan: [`.cursor/plans/config-driven_remaining_daefb0d3.plan.md`](.cursor/plans/config-driven_remaining_daefb0d3.plan.md)

```mermaid
flowchart LR
  subgraph sprint1 [Sprint1_Now]
    Config[Schema_and_domain_config]
    Wire[Orchestrator_wiring]
    Ingest[ETL_guides_validation]
    Tests[Offline_tests_docs]
    Ops[PG_sync_partial_reembed]
  end
  subgraph blocked [Blocked_by_translation]
    Translate[Article_EN_translation]
  end
  subgraph sprint2 [Sprint2_After]
    Reembed[Full_reembed]
    Live[Live_baseline_CI]
    Journey[EN_journey_tuning]
  end
  sprint1 --> Translate
  Translate --> sprint2
```

---

## Sprint 1 — Do now

### Config wiring (unwired YAML keys)

| Gap | Target |
|-----|--------|
| `vector_body` in schema | `build_vector_body()` in [`backend/tools/schema_config.py`](backend/tools/schema_config.py) → replace hardcoded body in [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py) line ~624 |
| `min_confidence_exit` | [`backend/tools/refinement_config.py`](backend/tools/refinement_config.py) → [`refinement_loop.py`](backend/orchestrator/refinement_loop.py) exit when confidence meets threshold |
| `runtime.graph_fields` | [`legal_graph.py`](backend/tools/legal_graph.py) `build_graph_facts()` reads schema |
| `force_graph_on_status()` | Wire in [`planner._maybe_graph_steps()`](backend/orchestrator/planner.py) alongside `profile.require_graph` |
| Hardcoded `_detect_domain()` | **NEW** [`config/domain_detection.yaml`](config/domain_detection.yaml) + [`domain_config.py`](backend/tools/domain_config.py) → planner, refinement_loop, agent_orchestrator |

### Ingestion parity

- Refactor [`ingestion/business_guides_ingest.py`](ingestion/business_guides_ingest.py) to schema builders (guides are EN-heavy — not blocked)
- Replace `_VALID_STATUS` / `_VALID_DOMAINS` in ETL with `allowed_manifest_statuses()` / `allowed_manifest_domains()`
- Add `case_law` + `official_sources` stubs to [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml); wire [`ingestion/pipeline.py`](ingestion/pipeline.py)

### Retrieval + tests

- Optional `apply_payload_boosts()` in [`hybrid_fusion.py`](backend/tools/hybrid_fusion.py)
- Extend [`tests/test_schema_config.py`](tests/test_schema_config.py), add domain + min_confidence tests
- Update [`final_architecture_v2.1.md`](final_architecture_v2.1.md), [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md)

### Ops (after code)

```bash
docker compose run --rm db-migrate
PYTHONPATH=backend python3 ingestion/sync_laws_to_pg.py --incremental
# ENABLE_PG_LAW_LOOKUP=1
python3 ingestion/etl_pipeline.py --validate-schema
python3 ingestion/etl_pipeline.py --incremental  # AR + placeholder EN OK
```

**Sprint 1 done when:** PG synced, all YAML keys wired on orchestrator path, offline tests + journey CI green, one partial re-embed applied.

---

## Sprint 2 — After translation (explicitly deferred)

| Deferred item | Why |
|---------------|-----|
| Full incremental re-embed with real `text_english` | Needs translated article bodies |
| `WRITE_BASELINE=1` live eval | EN article recall not representative yet |
| Weekly `retrieval-live-eval.yml` as CI gate | Needs populated baseline |
| CAT 25 EN-heavy `expect_retrieval_id` tuning | Needs live EN vectors |
| `retrieval_profiles.yaml` tuning from live recall | Needs live baseline |

**Sprint 2 gate:** User signals translation done (or ~80% article EN coverage on priority laws).

---

## Out of scope (both sprints)

- Legacy [`backend/app/`](backend/app/DEPRECATED.md) LangGraph stack
- Elastic/OpenSearch BM25, RAGAS, embedding A/B
