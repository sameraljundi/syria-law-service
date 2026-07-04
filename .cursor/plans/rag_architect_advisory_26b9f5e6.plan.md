---
name: RAG Architect Advisory
overview: Architectural assessment of the Syrian Legal AI RAG stack against the rag-architect skill workflow. The config-driven ingestion plan is largely implemented; remaining gaps are mostly wiring completeness, evaluation depth, and production observability—not foundational architecture.
todos:
  - id: wire-boost-graph
    content: "P0: Wire boost_fields, force_graph_tools/require_graph, and intent propagation; drive PG sync from pg_laws_columns()"
    status: completed
  - id: live-eval-gates
    content: "P1: Populate live retrieval baseline, gate ndcg@5, harden journey expect_retrieval_id and graph eval fixtures"
    status: completed
  - id: schema-strict
    content: "P2: Classify remaining manifest fields, upgrade validate_manifest_schema to errors, add keywords FTS and business_guides block"
    status: completed
  - id: observability
    content: "P3: Add Prometheus retrieval metrics, embedding/schema version tags, scheduled live eval workflow"
    status: completed
  - id: article-metadata
    content: "P4 (optional): Enable ingest_article_metadata and re-embed laws with nested article fields"
    status: completed
isProject: false
---

# RAG Architect Assessment & Recommendations

## Current Architecture (Strengths)

The stack aligns well with production RAG patterns for a legal domain:

```mermaid
flowchart LR
  subgraph ingest [Ingestion]
    Manifest[legislation_master.json]
    Schema[legal_node_schema.yaml]
    ETL[etl_pipeline.py]
    PGSync[sync_laws_to_pg.py]
  end
  subgraph stores [Stores]
    Qdrant[(Qdrant BGE-M3)]
    PG[(Postgres FTS)]
  end
  subgraph retrieve [Retrieval]
    Profiles[retrieval_profiles.yaml]
    Hybrid[hybrid_retrieval.py]
    Rerank[rerank.py]
    Refine[refinement_loop.py]
    Graph[legal_graph.py]
  end
  Manifest --> ETL
  Schema --> ETL
  Schema --> PGSync
  ETL --> Qdrant
  PGSync --> PG
  Profiles --> Hybrid
  Hybrid --> Rerank
  Rerank --> Refine
  Graph --> Refine
```

**What is already production-grade:**

| RAG Architect requirement | Status | Evidence |
|---------------------------|--------|----------|
| Hybrid search (vector + keyword) | **Done** | Qdrant dense + PG FTS + alias resolver, fused via RRF in [`backend/tools/hybrid_fusion.py`](backend/tools/hybrid_fusion.py) |
| Metadata filtering | **Done** | [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml) → `qdrant_filter_conditions()` in [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py); tenant ACL in [`config/tenant_access.yaml`](config/tenant_access.yaml) |
| Reranking before LLM | **Done** | [`backend/tools/rerank.py`](backend/tools/rerank.py) uses schema `RERANK` fields; env-gated |
| Domain-appropriate chunking | **Done** | Article-boundary splitting in [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py) (not blind 512-token chunks) |
| Metadata enrichment | **Done** | Rich payloads from [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml) via `build_law_payload()` |
| Idempotent ingestion | **Done** | MD5 doc hash + `data/sync_state.json` incremental upsert |
| Config decoupling | **Done** | Field roles, retrieval profiles, refinement budgets, graph triggers externalized |
| Retrieval metrics | **Partial** | recall@5 offline in [`tests/test_refinement_hybrid.py`](tests/test_refinement_hybrid.py); ndcg computed but ungated |

---

## RAG Architect Workflow Scorecard

### 1. Requirements Analysis — **Good**
- Intent-aware retrieval (LAW_LOOKUP, LEGAL_ANALYSIS, guides) with per-intent refinement budgets
- Bilingual (AR/EN) legal corpus with lifecycle/amendment graph needs
- Latency budgets per intent in [`config/refinement_policies.yaml`](config/refinement_policies.yaml)

### 2. Vector Store Design — **Good**
- Qdrant for dense vectors (BGE-M3, 1024-dim) with filterable payload fields
- Postgres for catalog + sparse leg (FTS) + `law_amendments` graph edges
- Dual-store split is appropriate for legal lookup vs semantic search

### 3. Chunking Strategy — **Good, one optional gap**
- Article-level semantic boundaries (correct for legislation)
- Overview points separate from article points (dual embedding strategy per `embedings.pdf`)
- **Gap:** `ingest_article_metadata: false` in schema — nested `articles.*` translated fields not yet embedded (plan phase F, optional quality win)

### 4. Retrieval Pipeline — **Mostly done, config holes**
- Query → profile resolution → dense + sparse → RRF → rerank → refinement loop
- **Critical gap:** `boost_fields` in profiles is **loaded but never applied** at runtime ([`backend/tools/retrieval_config.py`](backend/tools/retrieval_config.py) stores it; no consumer in hybrid/rerank)
- **Critical gap:** `require_graph` / `force_graph_tools` / `require_graph_facts` in YAML are **not wired** — planner still hardcodes graph tool steps in [`backend/orchestrator/planner.py`](backend/orchestrator/planner.py)
- **Bug risk:** `rag_search.search()` may not pass `intent` (only `search_with_stats` / executor path does)

### 5. Evaluation & Iteration — **Weakest area**
- Offline recall@5 with mock dense/sparse passes at 1.0 (26 cases) — **does not validate live Qdrant quality**
- Live baseline [`tests/baselines/retrieval_recall_live.json`](tests/baselines/retrieval_recall_live.json) is empty placeholder
- Journey `expect_retrieval_id` is **warning-only**; only `expect_graph_facts` hard-fails
- No faithfulness / citation-accuracy eval (RAGAS-style generation metrics)
- Prometheus has orchestrator latency/tokens only — **no retrieval-specific metrics** in [`backend/orchestrator/metrics.py`](backend/orchestrator/metrics.py)

---

## Config-Driven Plan: Remaining Gaps

Against [config-driven_ingestion_db2213d7.plan.md](.cursor/plans/config-driven_ingestion_db2213d7.plan.md) definition of done:

| Done criterion | Status | Gap |
|----------------|--------|-----|
| Every manifest field classified | **Partial** | ~711 warnings; `validate_manifest_schema()` emits warnings only, never errors ([`backend/tools/schema_config.py`](backend/tools/schema_config.py) L279) |
| ETL solely from config | **Mostly** | Embed body format (`Arabic:` / `English:`) still hardcoded; `vector_body` YAML key unused |
| PG full catalog + amendments | **Partial** | `pg_laws_columns()` imported in sync but **not used** — upsert SQL still hardcoded; amendment FK errors swallowed |
| Qdrant filters from profiles | **Done** | |
| Refinement/graph from YAML | **Partial** | Limits + regex wired; `force_graph_tools`, `min_confidence_exit` not wired |
| Labeled eval + CAT 7 pass | **Done** | Offline only |

---

## Prioritized Recommendations

### P0 — Close config/runtime drift (1–2 days)

These are "config says X but code ignores X" issues that undermine the architecture:

1. **Wire `boost_fields`** — Post-RRF score bump on payload field token overlap (or remove from YAML until implemented). Apply in [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) after fusion, before rerank.
2. **Wire graph triggers** — Planner `_maybe_graph_steps()` should read `force_graph_tools` from [`config/graph_triggers.yaml`](config/graph_triggers.yaml) instead of hardcoded tool list; call `force_graph_on_status()` where lifecycle profile matches.
3. **Fix `intent` propagation** — Ensure all `rag_search` entry points pass `intent` + `domain` so profile resolution is consistent.
4. **Use `pg_laws_columns()` in sync** — Drive [`ingestion/sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py) upsert from schema map; fix `scope: domain` mapping if incorrect.

### P1 — Evaluation hardening (2–3 days)

Per RAG Architect checkpoints (target recall@k >= 0.6, precision context >= 0.7 before trusting LLM output):

1. **Populate live baseline** — Run `test_refinement_hybrid.py --live --write-baseline` against docker stack; gate CI on recall >= 90% of live baseline (separate job or nightly).
2. **Gate ndcg@5** — Add to `--check-baseline` alongside recall (ranking regressions currently invisible).
3. **Harden journey retrieval checks** — Promote `expect_retrieval_id` from warning to failure for labeled CAT cases.
4. **Wire `expect_graph_tool` / `expect_graph_facts`** from [`tests/fixtures/retrieval_labels.json`](tests/fixtures/retrieval_labels.json) into offline eval harness.

### P2 — Schema completeness (1–2 days)

1. **Classify remaining ~711 manifest fields** in [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml) (`type_of_text`, `en_translated_at`, etc.) as `SKIP` or appropriate role.
2. **Upgrade validation** — Unknown keys → error (not warning) after classification pass; keep `--validate-schema` in CI.
3. **Keywords FTS** — Extend [`backend/tools/pg_law_lookup.py`](backend/tools/pg_law_lookup.py) `_fts_clause()` for JSONB `keywords` (schema already lists it).
4. **`business_guides` schema block** — Parallel to `sovereign_legal_nodes` if guides ingest is active.

### P3 — Production observability (1–2 days)

1. **Prometheus retrieval metrics** — `retrieval_dense_count`, `retrieval_sparse_count`, `retrieval_profile`, `hybrid_fusion_mode`, `refinement_stop_reason` (labels: intent, profile).
2. **Embedding version tag** — Store `embedding_model` + `schema_version` in Qdrant collection metadata and PG sync state for migration planning.
3. **Monthly live eval in runbook** — Already documented; automate via scheduled workflow.

### P4 — Optional quality (plan phase F, 2 days)

- Enable `ingest_article_metadata: true` and embed nested `articles.keywords_en`, `article_summary_en` when translated article metadata exists.
- Re-embed affected laws incrementally after enabling.

---

## MUST DO / MUST NOT Compliance

| Constraint | Verdict |
|------------|---------|
| Hybrid search for production | **Pass** |
| Metadata filters | **Pass** |
| Reranking | **Pass** (env-gated) |
| Idempotent ingestion | **Pass** |
| Measure precision/recall/MRR/NDCG | **Partial** — recall gated offline with mocks; live unmeasured |
| Evaluate embedding models on domain | **Not done** — BGE-M3 assumed; no documented comparison |
| Version embeddings / migration plan | **Not done** |
| Monitor retrieval over time | **Partial** — p95 journey only |
| No default 512 chunking | **Pass** — article boundaries |
| No cosine-only for multi-domain | **Pass** — hybrid + filters |
| Don't couple embedding to app code | **Pass** — schema config decouples field roles |

---

## Recommended Execution Order

```mermaid
flowchart TD
  P0[Wire boost_fields graph triggers intent PG columns]
  P1[Live baseline ndcg gate journey hardening]
  P2[Schema field classification strict validation]
  P3[Prometheus retrieval metrics embedding version]
  P4[Article metadata embed optional]
  P0 --> P1
  P1 --> P2
  P2 --> P3
  P3 --> P4
```

**Bottom line:** The foundational RAG architecture is sound and the config-driven refactor achieved its main goal (single schema source of truth, profile-based retrieval). The highest-risk gaps are **config/runtime drift** (declared but unwired YAML fields) and **evaluation blind spots** (offline mocks at 1.0 recall do not prove live retrieval quality). Address P0 + P1 before treating the system as production-validated per RAG Architect checkpoints.
