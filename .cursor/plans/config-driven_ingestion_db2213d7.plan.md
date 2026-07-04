---
name: Config-Driven Ingestion
overview: Restructure ingestion and retrieval around a single declarative field-role schema (from embedings.pdf), shared by Qdrant ETL, Postgres sync, hybrid retrieval, refinement, and graph enforcement—replacing scattered hardcoded field lists and intent rules.
todos:
  - id: schema-config
    content: Create config/legal_node_schema.yaml from embedings.pdf roles; add schema_config.py loaders and etl_pipeline --validate-schema
    status: completed
  - id: etl-config-driven
    content: Refactor etl_pipeline.py to build vector prefix, overview block, and payload from schema config; parity test on sample laws
    status: completed
  - id: pg-sync-extend
    content: Migration 005 + extend sync_laws_to_pg.py for full catalog columns and law_amendments; enable planner PG lookup after sync verified
    status: completed
  - id: retrieval-profiles
    content: Add config/retrieval_profiles.yaml + retrieval_config.py; wire hybrid_retrieval, pg_law_lookup FTS, executor CTX/CITE, rerank
    status: completed
  - id: behavior-config
    content: Externalize refinement_policies.yaml and graph_triggers.yaml; wire refinement_loop and planner _maybe_graph_steps
    status: completed
  - id: validate-docs
    content: Schema validation tests, update architecture/retrieval_tuning/runbook docs; tune labeled eval after profile migration
    status: completed
isProject: false
---

# Config-Driven Ingestion & Retrieval Plan

Ground truth: [`embedings.pdf`](embedings.pdf) field map and role tables already mirrored in [`final_architecture_v2.1.md`](final_architecture_v2.1.md). **Code still hardcodes behavior** in [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py) (`_embedding_prefix`, `REGISTER_FIELDS`), [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) (`_LEGAL_FILTER_DOMAINS`, `_status_filter`), [`backend/orchestrator/planner.py`](backend/orchestrator/planner.py) (`_STATUS_RE`, `_use_pg_law_lookup`), and [`backend/orchestrator/refinement_loop.py`](backend/orchestrator/refinement_loop.py) (intent budgets, regex detectors). [`ingestion/sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py) exists but syncs a thin slice and does not populate `law_amendments`.

```mermaid
flowchart TB
  subgraph config [config_layer]
    Schema[legal_node_schema.yaml]
    Retrieval[retrieval_profiles.yaml]
    Refine[refinement_policies.yaml]
    Graph[graph_triggers.yaml]
    Tenant[tenant_access.yaml]
  end
  subgraph ingest [ingestion]
    ETL[etl_pipeline.py]
    PGSync[sync_laws_to_pg.py]
  end
  subgraph runtime [orchestrator]
    Hybrid[hybrid_retrieval.py]
    Planner[planner.py]
    RefLoop[refinement_loop.py]
    Executor[executor.py]
  end
  Schema --> ETL
  Schema --> PGSync
  Schema --> Hybrid
  Retrieval --> Hybrid
  Retrieval --> Executor
  Refine --> RefLoop
  Graph --> Planner
  Tenant --> Hybrid
  ETL --> Qdrant[(Qdrant)]
  PGSync --> PG[(Postgres)]
```

---

## 1. Canonical schema role config

**Deliverable:** [`config/legal_node_schema.yaml`](config/legal_node_schema.yaml) — single source of truth for laws and guides.

**Role vocabulary** (from PDF + your spec):

| Role | Purpose |
|------|---------|
| `VECTOR` | Baked into BGE-M3 embedding at ingest |
| `VECTOR_OVERVIEW` | Embedded only on overview points |
| `FILTER` | Qdrant / PG pre-filter at query time |
| `BOOST` | Post-vector score adjustment |
| `RERANK` | Cross-encoder input fields |
| `CTX` | LLM answer context |
| `CITE` | Citation / `law_refs_display` |
| `GRAPH` | `legal_graph` / `graph_facts` inputs |
| `PG_ONLY` | Postgres catalog columns, not Qdrant |
| `SKIP` | Ignore at ingest |

**Structure:**

```yaml
collections:
  sovereign_legal_nodes:
    article:
      vector_prefix: [title_en, title_ar, reference, keywords, topics, ...]
      vector_body: [text_arabic, text_english]
      payload: [document_id, law_number, year, domain, status, ...]
      overview_vector: [validity, scope, relevant_provisions, ...]
    overview:
      vector: [vector_prefix, overview_block_fields]
  business_guides:
    # parallel block for guides manifest

pg:
  laws:
  columns: {canonical_id: PG_ONLY, title_en: PG_ONLY, ...}
  fts: [title_ar, title_en, summary_en, keywords]  # when synced
  law_amendments:
  sources: [amended_by, supersedes, superseded_by]
```

**Loader:** [`backend/tools/schema_config.py`](backend/tools/schema_config.py) (runtime) + thin mirror in [`ingestion/schema_config.py`](ingestion/schema_config.py) (ETL, no orchestrator deps).

**Validation:** `python ingestion/etl_pipeline.py --validate-schema` — asserts every manifest field in a sample doc is classified; fails on unknown keys. Seed roles from PDF tables in [`embedings.pdf`](embedings.pdf) lines 38–150 and architecture doc lines 326–379.

---

## 2. Refactor ETL to consult schema config

**File:** [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py)

| Today (hardcoded) | After |
|-------------------|-------|
| `_embedding_prefix()` field list | `schema.article.vector_prefix` joined in order |
| `_register_fields` / `_descriptive_fields` tuples | `VECTOR_OVERVIEW` + payload roles from YAML |
| Inline `payload={...}` dict (~30 keys) | `build_payload(doc, point_type)` from config |
| `articles.*` ignored | Phase 2b: optional `article_overrides` + nested `keywords_en`, `article_summary_en` when `ingest_article_metadata: true` in config |

**Behavior parity:** Run incremental ingest on 3–5 known laws; compare point counts and payload keys before/after. No `--recreate` required for validation.

**Article points (unchanged semantics, config-driven):**

- **Embed:** prefix fields + `Arabic:` / `English:` body (PDF / `text_raw`)
- **Payload-only:** `domain`, `status`, `effective_date`, `amended_by`, `supersedes`, `superseded_by`, `parliament_nid`, `instrument_type`, etc.

**Overview points:** overview block built from `VECTOR_OVERVIEW` fields; same dual embed+payload pattern as PDF section 2.2.

---

## 3. Expand Postgres sync (config-driven)

**File:** [`ingestion/sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py) — extend, do not replace.

**Migration** [`migrations/005_laws_catalog_extend.sql`](migrations/005_laws_catalog_extend.sql):

- Add columns: `domain TEXT`, `instrument_type TEXT`, `issuer TEXT`, `entry_into_force_date DATE`, `end_of_application_date DATE`, `application_note TEXT`, `full_text_url TEXT` (if missing)
- GIN FTS on `summary_en` + optional `keywords` JSONB when synced

**`law_amendments` sync:** After upserting all laws, read `amended_by`, `supersedes`, `superseded_by` from manifest via config `pg.law_amendments.sources`; upsert edges with `ON CONFLICT DO NOTHING`.

**Column mapping:** Driven by `config/legal_node_schema.yaml` `pg.laws.columns` — same manifest→PG map ETL uses for payload identity fields.

**Operational change:** Document that [`migrations/001_create_laws_table.sql`](migrations/001_create_laws_table.sql) seed rows are **bootstrap only**; full catalog comes from `sync_laws_to_pg.py --incremental` after manifest ingest. Update [`backend/orchestrator/planner.py`](backend/orchestrator/planner.py) comment at line 11 and default `_use_pg_law_lookup` to true once sync is verified.

**PG usage post-sync:**

| Use | Module |
|-----|--------|
| Catalog lookup (no RAG) | `pg_law_lookup.get_law_by_id` |
| Hybrid sparse leg | `hybrid_retrieval.sparse_search` → FTS columns from config |
| Guardrails `law_exists` | `guardrails.py` / corpus |
| Graph amendment chain | `legal_graph.py` prefers PG `law_amendments` |

---

## 4. Retrieval profiles config (replace hardcoded filters/boosts)

**Deliverable:** [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml)

```yaml
profiles:
  default:
    qdrant_filters: {status: [in_force, amended, active]}
  tax_query:
    match: {intent: LAW_LOOKUP, domain: tax}
    qdrant_filters: {domain: tax, status: [in_force, amended]}
    boost_fields: [title_en, law_number, keywords]
  law_lookup:
    match: {intent: LAW_LOOKUP}
    qdrant_filters: {status: [in_force, amended, repealed]}
    boost_fields: [title_en, title_ar, law_number]
  lifecycle:
    match: {query_patterns: [amended, in_force, repealed, ...]}
    require_graph: true
```

**Loader:** [`backend/tools/retrieval_config.py`](backend/tools/retrieval_config.py) — `resolve_profile(intent, domain, query) -> Profile`.

**Wire into:**

| Module | Change |
|--------|--------|
| [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) | Replace `_LEGAL_FILTER_DOMAINS` / `_status_filter` with profile `qdrant_filters`; build Qdrant `Filter` from config |
| [`backend/tools/pg_law_lookup.py`](backend/tools/pg_law_lookup.py) | FTS column list from `schema.pg.fts` |
| [`backend/orchestrator/executor.py`](backend/orchestrator/executor.py) | `_build_tagged_retrieval_context` uses `CTX` fields; `_extract_display_refs` uses `CITE` fields from schema |
| [`backend/tools/rerank.py`](backend/tools/rerank.py) | Rerank text assembly from `RERANK` role list |

**Intent→profile resolution:** Planner passes `intent` + detected `domain` on `Plan.metadata`; hybrid search reads profile at search time. No more domain/status lists inside `rag_search.py`.

---

## 5. Externalize refinement and graph behavior

### 5a. Refinement policies

**File:** [`config/refinement_policies.yaml`](config/refinement_policies.yaml)

Move [`refinement_loop.refinement_limits()`](backend/orchestrator/refinement_loop.py) tables and `_AMENDED_RE` into config:

```yaml
intents:
  LEGAL_ANALYSIS:
    max_rounds: 3
    latency_budget_ms: 60000
    min_confidence_exit: medium
  LAW_LOOKUP:
    max_rounds: 2
    latency_budget_ms: 45000
light_profile:
  max_rounds: 1
  latency_budget_ms: 15000
```

`refinement_loop.py` loads policy; env vars remain as overrides (existing pattern in [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md)).

### 5b. Graph triggers

**File:** [`config/graph_triggers.yaml`](config/graph_triggers.yaml)

Replace hardcoded [`planner._STATUS_RE`](backend/orchestrator/planner.py) and [`refinement_loop._AMENDED_RE`](backend/orchestrator/refinement_loop.py) with locale-keyed regex/keyword lists:

```yaml
force_graph_tools:
  - patterns: ["amended", "in force", "معدل", "نافذ", ...]
    tools: [check_law_status, get_amendment_chain]
require_graph_facts: true  # aligns with journey CAT 7 expectations
```

Planner `_maybe_graph_steps` reads triggers; maps to existing `LawGraphAgent` tools.

### 5c. Tenant ACL (already started)

Keep [`config/tenant_access.yaml`](config/tenant_access.yaml); ensure hybrid dense/sparse both consult `access_tiers_from_metadata` + `allowed_domains` — no tenant branches in tool code.

---

## 6. Testing, docs, and rollout

| Check | Command / artifact |
|-------|-------------------|
| Schema coverage | `etl_pipeline.py --validate-schema` |
| Offline fusion (unchanged) | `test_refinement_hybrid.py --eval-labels --check-baseline` |
| PG sync smoke | `sync_laws_to_pg.py --limit 50 --dry-run` then full `--incremental` |
| Journey CAT 7 | `test_query_journey.py` + `check_journey_refinement.py` |
| Live recall (monthly) | per [`docs/operations/runbook.md`](docs/operations/runbook.md) |

**Docs to update:**

- [`final_architecture_v2.1.md`](final_architecture_v2.1.md) — point role tables at `config/legal_node_schema.yaml` as canonical
- [`docs/retrieval_tuning.md`](docs/retrieval_tuning.md) — retrieval profiles + baseline refresh
- [`docs/operations/runbook.md`](docs/operations/runbook.md) — add PG sync + schema validate to monthly checklist

---

## Execution order (recommended)

| Phase | Focus | Risk |
|-------|-------|------|
| **A** | `legal_node_schema.yaml` + loaders + `--validate-schema` | Low — no runtime change |
| **B** | ETL refactor (parity test on sample laws) | Medium — re-embed on deploy |
| **C** | PG migration + `sync_laws_to_pg` amendments + enable planner PG | Medium — DB migration |
| **D** | `retrieval_profiles.yaml` + hybrid/executor wiring | Medium — behavior change; tune via labeled eval |
| **E** | `refinement_policies.yaml` + `graph_triggers.yaml` | Low — config extraction |
| **F** | Article-level `articles.*` metadata in embed (optional) | Medium — quality win for translated article fields |

**Estimated effort:** 8–12 dev-days (A+B: 3d, C: 2d, D: 3d, E: 1d, F: 2d optional).

---

## Definition of done

- Every manifest field has a declared role in `legal_node_schema.yaml`; `--validate-schema` passes
- ETL builds vectors/payloads solely from config (no duplicate field tuples in Python)
- PG holds full law catalog + `law_amendments`; sparse hybrid leg uses config FTS columns
- Qdrant filters and boosts come from `retrieval_profiles.yaml`, not hardcoded domain lists
- Refinement budgets and graph forcing read YAML; env vars override only
- Labeled eval + journey CAT 7 still pass after profile tuning

## Out of scope

- Elastic/OpenSearch BM25 (PG FTS remains sparse leg)
- New agent types or corpus ingest pipelines beyond manifest
- Automatic embedding model swap (BGE-M3 assumed)

## Key files to leverage (not rewrite)

- [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py) — `_embedding_prefix`, `build_overview_point`, `process_document`
- [`ingestion/sync_laws_to_pg.py`](ingestion/sync_laws_to_pg.py) — incremental sync + state file pattern
- [`backend/tools/hybrid_retrieval.py`](backend/tools/hybrid_retrieval.py) — fusion already config-friendly via env
- [`config/tenant_access.yaml`](config/tenant_access.yaml) — precedent for YAML-driven policy
