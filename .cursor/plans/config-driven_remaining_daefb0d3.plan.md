---
name: Config-Driven Remaining
overview: "Two-sprint plan: Sprint 1 (now) completes all config-driven work not blocked by translation; Sprint 2 (post-translation) covers full re-embed, live baseline, and EN-quality tuning."
todos:
  - id: sprint1-ops
    content: "Sprint 1: PG sync, ENABLE_PG_LAW_LOOKUP=1, schema validate, one incremental re-embed for config/schema (not waiting for translation)"
    status: in_progress
  - id: sprint1-config-wiring
    content: "Sprint 1: vector_body, min_confidence_exit, graph_fields, force_graph_on_status, domain_detection.yaml"
    status: pending
  - id: sprint1-ingestion
    content: "Sprint 1: business_guides schema ingest, ETL validation from config, case_law/official_sources stubs"
    status: pending
  - id: sprint1-retrieval-tests
    content: "Sprint 1: Retrieval polish (enum boosts, pattern docs), unit tests, offline eval, architecture docs"
    status: pending
  - id: sprint2-reembed
    content: "Sprint 2 (post-translation): Full incremental re-embed of all translated laws + articles.* metadata"
    status: pending
  - id: sprint2-live-eval
    content: "Sprint 2: Live retrieval baseline write, EN-heavy journey CAT 25 pass, profile tuning from live eval"
    status: pending
isProject: false
---

# Config-Driven Ingestion — Remaining Work Plan

**Scope:** Orchestrator path only ([`backend/main_orchestrator.py`](backend/main_orchestrator.py) :8010). Legacy [`backend/app/`](backend/app/DEPRECATED.md) stays deprecated.

**User directive:** Execute **Sprint 1 now** (everything not blocked by translation). **Sprint 2** runs after article translation finishes.

```mermaid
flowchart LR
  subgraph sprint1 [Sprint 1 Now]
    Ops[PG sync + config re-embed]
    Wire[Config wiring B1-B5]
    Ingest[Guides + ETL validation]
    Tests[Offline tests + docs]
  end
  subgraph translation [Translation pipeline]
    Translate[Article EN translation]
  end
  subgraph sprint2 [Sprint 2 Post-translation]
    Reembed[Full incremental re-embed]
    Live[Live baseline + EN tuning]
  end
  sprint1 --> translation
  translation --> sprint2
```

---

## Sprint 1 — Do now (not blocked by translation)

### 1A. Data plane ops (partial)

| Step | Do now? | Notes |
|------|---------|-------|
| `docker compose run --rm db-migrate` | Yes | No translation dependency |
| `python ingestion/sync_laws_to_pg.py --incremental` | Yes | Catalog metadata from manifest |
| `ENABLE_PG_LAW_LOOKUP=1` | Yes | After sync verified |
| `python ingestion/etl_pipeline.py --incremental` | Yes (once) | Picks up schema/config + AR text + law-level EN fields; placeholder for missing article EN is OK |
| `python ingestion/etl_pipeline.py --validate-schema` | Yes | Fix manifest errors if any |
| `scripts/run_live_retrieval_eval.sh` + `WRITE_BASELINE=1` | **No** → Sprint 2 | EN article recall not representative yet |
| Weekly `retrieval-live-eval.yml` as CI gate | **No** → Sprint 2 | Enable after baseline populated |

### 1B. Config wiring (Phases B1–B5) — all now

- **`build_vector_body()`** — [`schema_config.py`](backend/tools/schema_config.py) + [`etl_pipeline.py`](ingestion/etl_pipeline.py); handles missing EN via placeholder
- **`min_confidence_exit`** — [`refinement_config.py`](backend/tools/refinement_config.py) → [`refinement_loop.py`](backend/orchestrator/refinement_loop.py)
- **`runtime.graph_fields`** — [`legal_graph.py`](backend/tools/legal_graph.py) reads schema
- **`force_graph_on_status()`** — wire in [`planner._maybe_graph_steps()`](backend/orchestrator/planner.py)
- **`config/domain_detection.yaml`** + [`domain_config.py`](backend/tools/domain_config.py); replace [`planner._detect_domain()`](backend/orchestrator/planner.py)

### 1C. Ingestion parity (Phases C1–C3) — all now

- **Business guides** — refactor [`business_guides_ingest.py`](ingestion/business_guides_ingest.py) to use `collections.business_guides` schema (guides are already EN-heavy)
- **ETL validation** — replace `_VALID_STATUS` / `_VALID_DOMAINS` from config
- **Case-law / official-sources** — schema stubs + [`pipeline.py`](ingestion/pipeline.py) defaults

### 1D. Retrieval polish (Phase D) — all now

- Optional `apply_payload_boosts()` for enum fields (`status`, `instrument_type`)
- Document canonical query-pattern source in [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md)
- Document PG fallback bypass in [`agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py)

### 1E. Tests and docs (Phase E, partial) — now

| Do now | Defer to Sprint 2 |
|--------|-------------------|
| Extend [`tests/test_schema_config.py`](tests/test_schema_config.py) | EN-heavy live eval cases |
| Domain + `min_confidence_exit` unit tests | Commit [`retrieval_recall_live.json`](tests/baselines/retrieval_recall_live.json) |
| Offline `--eval-labels --check-baseline` (mocks) | Full journey CAT 25 retrieval-id hardening on live stack |
| Update [`final_architecture_v2.1.md`](final_architecture_v2.1.md) | Profile tuning from live recall |
| CI: [`journey.yml`](.github/workflows/journey.yml) offline gates | Enable live baseline gate in weekly workflow |

### Sprint 1 definition of done

- PG full catalog + amendments synced; `ENABLE_PG_LAW_LOOKUP=1`
- All unwired YAML keys wired on orchestrator path
- Guides ingest schema-driven; ETL validation from config
- One incremental re-embed for current schema (AR + partial EN OK)
- Offline tests + journey CI green
- **Does not require** full article translation or live EN baseline

**Sprint 1 effort:** ~4–6 dev-days

---

## Sprint 2 — After translation completes

Run when manifest article EN is substantially complete (or per agreed coverage threshold, e.g. priority laws + 80% articles).

### 2A. Full re-embed

```bash
python ingestion/etl_pipeline.py --incremental
```

- All `text_english` article bodies updated (no more placeholder text in vectors)
- Nested `articles.keywords_en`, `article_summary_en` embedded via `ingest_article_metadata: true`
- Sidecar `*_en_translated.json` files picked up automatically
- Hash-based incremental — only changed laws re-processed

### 2B. Live retrieval quality

```bash
scripts/run_live_retrieval_eval.sh
WRITE_BASELINE=1 scripts/run_live_retrieval_eval.sh
```

- Populate [`retrieval_recall_live.json`](tests/baselines/retrieval_recall_live.json)
- Enable [`retrieval-live-eval.yml`](.github/workflows/retrieval-live-eval.yml) as meaningful gate
- Tune [`retrieval_profiles.yaml`](config/retrieval_profiles.yaml) if live recall below baseline floor

### 2C. Journey validation (EN-heavy)

- Run full [`test_query_journey.py`](tests/test_query_journey.py) — CAT 25 `expect_retrieval_id` cases
- Spot-check English article-level answers cite correct `document_id` + article
- Optional: add `translation_coverage` stat to manifest `_schema.stats` for ops dashboard

### Sprint 2 definition of done

- Live baseline committed with non-null `recall_at_5` / `ndcg_at_5`
- Weekly live eval workflow green
- EN-heavy journey cases pass retrieval-id checks on live stack
- No vectors contain `"English translation pending/unavailable."` for translated laws

**Sprint 2 effort:** ~1–2 dev-days (mostly ops + tuning)

---

## Already done (do not re-implement)

- [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml) + loaders
- Law ETL from config, PG sync from `pg_laws_columns()`
- Retrieval profiles + hybrid path, CTX/CITE/RERANK
- Refinement budgets + graph triggers YAML
- `ingest_article_metadata: true`, offline ndcg gate, Prometheus retrieval metrics

---

## Explicitly out of scope (both sprints)

- Retiring [`backend/app/`](backend/app/) LangGraph stack
- Elastic/OpenSearch BM25
- RAGAS / faithfulness eval
- Embedding model A/B comparison

---

## Execution order summary

| Sprint | When | Focus |
|--------|------|-------|
| **1** | **Now** | Config wiring, PG sync, guides schema, offline tests, partial re-embed |
| **Translation** | Parallel / ongoing | Article EN + manifest `articles.*` |
| **2** | After translation | Full re-embed, live baseline, EN journey tuning |

---

## Sprint 1 — Implementation checklist (ordered)

### Step 1: Schema + domain config (no translation dependency)

| File | Change |
|------|--------|
| **NEW** [`config/domain_detection.yaml`](config/domain_detection.yaml) | Keyword lists per domain (labor, tax, investment, criminal, property) |
| **NEW** [`backend/tools/domain_config.py`](backend/tools/domain_config.py) | `load_domain_config()`, `detect_domain(query)` with builtin fallback |
| [`backend/tools/schema_config.py`](backend/tools/schema_config.py) | Add `vector_body_fields()`, `build_vector_body()`, `build_guide_embed_text()`, `build_guide_payload()`, `allowed_manifest_statuses()`, `allowed_manifest_domains()`, `_guides_collection()` |
| [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml) | Add `case_law` + `official_sources` collection stubs (vector_prefix, payload, document_type) |

Mirror `schema_config.py` additions in [`ingestion/schema_config.py`](ingestion/schema_config.py) (or shared import path already used by ETL).

### Step 2: Wire orchestrator config (no translation dependency)

| File | Change |
|------|--------|
| [`backend/tools/refinement_config.py`](backend/tools/refinement_config.py) | Add `min_confidence_exit(intent_name) -> str` reading `refinement_policies.yaml` |
| [`backend/orchestrator/refinement_loop.py`](backend/orchestrator/refinement_loop.py) | Exit loop when `confidence >= min_confidence_exit`; import `detect_domain` from `domain_config` |
| [`backend/orchestrator/planner.py`](backend/orchestrator/planner.py) | Replace `_detect_domain` with `domain_config.detect_domain`; in `_maybe_graph_steps` use `force_graph_on_status()` alongside `profile.require_graph` |
| [`backend/orchestrator/agent_orchestrator.py`](backend/orchestrator/agent_orchestrator.py) | Import `detect_domain` from `domain_config` |
| [`backend/tools/legal_graph.py`](backend/tools/legal_graph.py) | `build_graph_facts()` reads field list from `schema_config.runtime_fields("graph")` |

### Step 3: Ingestion parity (no translation dependency)

| File | Change |
|------|--------|
| [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py) | Replace hardcoded `Arabic:/English:` body with `build_vector_body()`; replace `_VALID_STATUS`/`_VALID_DOMAINS` with schema helpers |
| [`ingestion/business_guides_ingest.py`](ingestion/business_guides_ingest.py) | Use `build_guide_embed_text()` + `build_guide_payload()`; map `text_en`→`text_english` for executor compat |
| [`ingestion/pipeline.py`](ingestion/pipeline.py) | Read case_law/official_sources prefix+payload defaults from schema stubs |

### Step 4: Retrieval polish (no translation dependency)

| File | Change |
|------|--------|
| [`backend/tools/hybrid_fusion.py`](backend/tools/hybrid_fusion.py) | Add optional `apply_payload_boosts()` for enum fields (`status`, `instrument_type`) |
| [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) | Call `apply_payload_boosts` when profile specifies boost enums |
| [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md) | Document query-pattern source + PG fallback bypass note |

### Step 5: Tests + docs (no translation dependency)

| File | Change |
|------|--------|
| [`tests/test_schema_config.py`](tests/test_schema_config.py) | Tests for `build_vector_body`, guide builders, `allowed_manifest_*` |
| **NEW** `tests/test_domain_config.py` | Keyword detection per domain |
| [`tests/test_refinement_hybrid.py`](tests/test_refinement_hybrid.py) | `min_confidence_exit` early-exit case |
| [`final_architecture_v2.1.md`](final_architecture_v2.1.md) | Sprint 1 config wiring diagram |

### Step 6: Ops (run after code lands)

```bash
docker compose run --rm db-migrate
PYTHONPATH=backend python3 ingestion/sync_laws_to_pg.py --incremental
# Set ENABLE_PG_LAW_LOOKUP=1 in orchestrator env
python3 ingestion/etl_pipeline.py --validate-schema
python3 ingestion/etl_pipeline.py --incremental   # needs torch/GPU; AR + placeholder EN OK
python3 ingestion/business_guides_ingest.py       # if guides manifest ready
```

Verify:

```bash
PYTHONPATH=backend python3 tests/test_schema_config.py
PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --check-baseline
```

---

## Sprint 2 — Gate + checklist (after translation)

**Start when:** manifest article `text_english` is substantially complete (agreed threshold: priority laws + ~80% articles, or user signals "translation done").

| Step | Action |
|------|--------|
| Re-embed | `python3 ingestion/etl_pipeline.py --incremental` — real EN bodies, `articles.*` metadata |
| Live baseline | `WRITE_BASELINE=1 scripts/run_live_retrieval_eval.sh` → commit [`tests/baselines/retrieval_recall_live.json`](tests/baselines/retrieval_recall_live.json) |
| CI gate | Enable meaningful checks in [`.github/workflows/retrieval-live-eval.yml`](.github/workflows/retrieval-live-eval.yml) |
| Journey | Full [`tests/test_query_journey.py`](tests/test_query_journey.py) CAT 25 `expect_retrieval_id` on live stack |
| Tune | Adjust [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml) from live recall if below floor |

**Sprint 2 explicitly deferred:** live baseline write, weekly live CI gate, EN-heavy journey hardening, profile tuning from live eval.
