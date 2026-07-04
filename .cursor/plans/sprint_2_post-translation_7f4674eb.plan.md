---
name: Sprint 2 Post-Translation
overview: Refresh Qdrant vectors and Postgres catalog from the translated manifest, validate live retrieval quality, commit the live baseline, and harden CI/journey gates now that translate_legislation_manifest.py has completed.
todos:
  - id: s2-preflight
    content: Run validate-schema + unit tests; confirm manifest parses after translation
    status: completed
  - id: s2-reembed
    content: Incremental ETL re-embed; verify translated metadata in Qdrant for priority laws (18, 25, 11)
    status: completed
  - id: s2-pg-sync
    content: sync_laws_to_pg --incremental + verify_pg_sync; restart orchestrator with PG lookup enabled
    status: completed
  - id: s2-live-baseline
    content: Run live retrieval eval, tune profiles if needed, commit retrieval_recall_live.json with non-null metrics
    status: completed
  - id: s2-journey-cat25
    content: Full test_query_journey.py with CAT 25 expect_retrieval_id cases passing on live stack
    status: completed
  - id: s2-ci-ingest
    content: Add ingest step to journey.yml and retrieval-live-eval.yml so CI has vectors; confirm weekly live gate passes
    status: completed
isProject: false
---

# Sprint 2 — Post-Translation Quality & Ops

**Canonical runbook:** Follow [`data/REMINDER_AFTER_TRANSLATION.md`](data/REMINDER_AFTER_TRANSLATION.md) **in order** (steps 1→2→3). Sprint 2 adds live baseline + CI on top of that checklist.

**Gate satisfied:** Translation completed via [`data/translate_legislation_manifest.py`](data/translate_legislation_manifest.py) (document `title_en`/`summary_en` + nested `articles.keywords_en`/`article_summary_en`).

**Sprint 1 already done:** Config wiring, `ENABLE_PG_LAW_LOOKUP=1` default in [`docker-compose.yml`](docker-compose.yml), `db-migrate` includes **003 + 005** (reminder doc only mentions 003).

## REMINDER checklist (do this first)

| Step | [`REMINDER_AFTER_TRANSLATION.md`](data/REMINDER_AFTER_TRANSLATION.md) | Sprint 2 notes |
|------|-----------------------------------------------------------------------|----------------|
| **1** | `python3 ingestion/etl_pipeline.py --incremental` | Picks up `title_en`, `summary_en`, article metadata; then `scripts/validate_retrieval_ids.py` (orchestrator on :8010) |
| **2** | `sync_laws_to_pg.py --incremental` + `verify_pg_sync.py` | Use `docker compose run --rm db-migrate` first; expect ~2,305 rows |
| **3** | `ENABLE_PG_LAW_LOOKUP=1` + `test_query_journey.py` | **Already default** in compose; restart orchestrator after PG sync |

**No per-law full body translation required** before these steps — manifest metadata from `translate_legislation_manifest.py` is enough.

```mermaid
flowchart TD
  subgraph phase1 [Phase1_DataPlane]
    Validate[validate_schema]
    Reembed[etl_incremental]
    PGsync[sync_laws_to_pg]
    Verify[verify_pg_and_vectors]
  end
  subgraph phase2 [Phase2_Quality]
    Smoke[validate_retrieval_ids]
    LiveEval[live_retrieval_eval]
    Baseline[commit_live_baseline]
    Journey[query_journey_CAT25]
  end
  subgraph phase3 [Phase3_CI]
    Workflow[retrieval_live_eval_yml]
    Tune[retrieval_profiles_if_needed]
  end
  phase1 --> phase2 --> phase3
```

---

## What translation changed (and what re-embed will pick up)

| Source | Fields updated | ETL behavior |
|--------|----------------|--------------|
| [`translate_legislation_manifest.py`](data/translate_legislation_manifest.py) | `title_en`, `summary_en`, `articles.*_en` | Manifest `doc_hash` changes → **incremental re-embed processes changed laws** |
| EN PDF / `*_en_translated.json` | Full `text_english` bodies | **Not in scope** unless those files exist separately |

Vectors will gain richer **prefix + `build_article_metadata_lines()`** (keywords/summaries). Article body may still show `"English translation pending/unavailable."` where no EN PDF/sidecar exists — acceptable for this sprint; CAT 25 tests anchor on **law `document_id`**, not article prose.

---

## Phase 1 — Data plane refresh

### 1A. Pre-flight

```bash
python3 ingestion/etl_pipeline.py --validate-schema
PYTHONPATH=backend python3 tests/test_schema_config.py
```

Confirm manifest parses (prior note about JSON error at ~line 53903 in [`docs/operations/rag_architect_followups.md`](docs/operations/rag_architect_followups.md) — abort if validate fails).

### 1B. Full incremental re-embed

```bash
docker compose up -d postgres qdrant
docker compose run --rm db-migrate   # includes 005_laws_catalog_extend.sql

# Re-embed changed manifest docs (hash-based skip)
docker compose --profile ingest run --rm ingestion \
  python /app/ingestion/etl_pipeline.py --incremental
```

**Why incremental is sufficient:** [`ingestion/etl_pipeline.py`](ingestion/etl_pipeline.py) hashes the full manifest document (`json.dumps(doc)`), so any translated field triggers re-processing.

**If count is unexpectedly low:** touch `_schema.stats` or delete [`data/sync_state.json`](data/sync_state.json) entries for priority laws, then re-run.

**Verify enrichment landed** (sample 3 priority laws: 18, 25, 11):

```bash
# Scroll Qdrant payload: summary_en / keywords in vector prefix; no stale-only AR prefix
curl -s "http://localhost:6333/collections/sovereign_legal_nodes/points/scroll" \
  -H 'Content-Type: application/json' \
  -d '{"filter":{"must":[{"key":"document_id","match":{"value":"SYR_LAW_18_2021"}}]},"limit":2,"with_payload":true}'
```

### 1C. Postgres catalog sync

```bash
docker compose --profile ingest run --rm \
  -e POSTGRES_URL=postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db \
  ingestion python /app/ingestion/sync_laws_to_pg.py --incremental

python3 scripts/verify_pg_sync.py   # expect ~2305 rows per manifest _schema.stats
```

`ENABLE_PG_LAW_LOOKUP=1` is already default on orchestrator in compose; restart orchestrator after sync:

```bash
docker compose up -d orchestrator
```

---

## Phase 2 — Retrieval quality validation

### 2A. Smoke retrieval IDs

```bash
scripts/validate_retrieval_ids.py
# Covers SYR_LAW_25 (AR), SYR_LAW_18 (EN)
```

### 2B. Live labeled eval + baseline

Requires running stack (Qdrant with fresh vectors + Ollama for embeddings if live eval re-embeds; hybrid search uses existing Qdrant vectors):

```bash
scripts/run_live_retrieval_eval.sh
# Review failures on stderr (LIVE_RECALL_FAILURES)

WRITE_BASELINE=1 scripts/run_live_retrieval_eval.sh
```

**Commit** populated [`tests/baselines/retrieval_recall_live.json`](tests/baselines/retrieval_recall_live.json) — replace `recall_at_5: null` / `ndcg_at_5: null` with measured values.

Current baseline (placeholder):

```json
{"mode":"live","recall_at_5":null,"ndcg_at_5":null,"case_count":26}
```

Gate logic in [`tests/test_refinement_hybrid.py`](tests/test_refinement_hybrid.py): fails if live recall@5 drops >10% below committed baseline.

### 2C. Full journey — CAT 25 focus

```bash
QUERY_JOURNEY_TIMEOUT=300 python3 tests/test_query_journey.py
python3 scripts/check_journey_p95.py test_results.json
```

**CAT 25 cases** ([`tests/golden_cases_expanded.py`](tests/golden_cases_expanded.py)):

| Case | Query | `expect_retrieval_id` |
|------|-------|----------------------|
| foreign_ownership_law11 | Law 11/2011 foreign property | `SYR_LAW_11` |
| companies_29_2011 | Decree 29/2011 company types | `SYR_LAW_29` |
| arbitration_4_2008 | Arbitration agreement requirements | `SYR_LAW_4` |
| tax_evasion_25_2003_ar | Tax evasion Law 25 (AR) | `SYR_LAW_25` |

Journey already **fails** (not warns) on `expect_retrieval_id` mismatch per Sprint 1.

### 2D. Profile tuning (only if live eval below floor)

Edit [`config/retrieval_profiles.yaml`](config/retrieval_profiles.yaml):

- `law_lookup.boost_fields` / `payload_boost_fields`
- `tax_query.qdrant_filters`
- `lifecycle.require_graph` for amended-law queries

Re-run live eval; commit baseline only after intentional improvement.

Optional RRF sweep: `PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --sweep-k`

---

## Phase 3 — CI hardening

### 3A. Fix workflow data gap

Both [`.github/workflows/journey.yml`](.github/workflows/journey.yml) and [`.github/workflows/retrieval-live-eval.yml`](.github/workflows/retrieval-live-eval.yml) start **empty Qdrant** with no ingest step — live/journey tests cannot pass on CI without vectors.

**Add ingest step** after `db-migrate` (ingest profile, incremental, CPU-only BGE-M3 — budget ~30–90 min in CI):

```yaml
- name: Ingest legislation vectors
  run: |
    docker compose --profile ingest run --rm ingestion \
      python /app/ingestion/etl_pipeline.py --incremental
```

Alternative (faster CI): cache `qdrant_storage` artifact from a manual seed job — only if ingest time is prohibitive.

### 3B. Enable live eval gate

After baseline committed with non-null metrics:

- [`retrieval-live-eval.yml`](.github/workflows/retrieval-live-eval.yml) `--check-baseline` becomes meaningful (currently warns and passes when `recall_at_5` is null)
- Scheduled Monday run can refresh baseline on `main` (already configured)

### 3C. Optional ops stat

Add `translation_coverage` to manifest `_schema.stats` in translate script output (documents with `title_en`, articles with `article_summary_en`) for dashboard — low priority.

---

## Definition of done

| Criterion | Verification |
|-----------|--------------|
| Incremental re-embed completed | Ingest log shows N changed docs; Qdrant point count stable/grown |
| Translated metadata in vectors | Spot-check `summary_en`/`keywords_en` in payloads/prefix for priority laws |
| PG catalog synced | `verify_pg_sync.py` ≥ manifest `total_documents` |
| Live baseline committed | `retrieval_recall_live.json` has non-null `recall_at_5` and `ndcg_at_5` |
| CAT 25 journey passes | `test_query_journey.py` — 4 retrieval-anchor cases green |
| Weekly live CI meaningful | Workflow includes ingest + `--check-baseline` passes |

**Explicitly deferred (out of Sprint 2):**

- Full article **body** EN translation (sidecars / EN PDFs) — not produced by `translate_legislation_manifest.py`
- Legacy [`backend/app/`](backend/app/DEPRECATED.md) stack
- RAGAS / faithfulness eval, Elastic BM25, embedding A/B

---

## Execution order (copy-paste runbook)

Aligned with [`data/REMINDER_AFTER_TRANSLATION.md`](data/REMINDER_AFTER_TRANSLATION.md):

```bash
# 0. Stack + migrate (before reminder step 2)
docker compose up -d postgres qdrant orchestrator
docker compose run --rm db-migrate

# REMINDER step 1 — Re-ingest Qdrant
python3 ingestion/etl_pipeline.py --incremental
# orchestrator must be on :8010
python3 scripts/validate_retrieval_ids.py

# REMINDER step 2 — Sync Postgres
python3 ingestion/sync_laws_to_pg.py --incremental
python3 scripts/verify_pg_sync.py

# REMINDER step 3 — PG lookup (compose default ENABLE_PG_LAW_LOOKUP=1; restart if needed)
docker compose up -d orchestrator
QUERY_JOURNEY_TIMEOUT=300 python3 tests/test_query_journey.py

# Sprint 2 extras — live baseline + CI (after reminder steps pass)
scripts/run_live_retrieval_eval.sh
WRITE_BASELINE=1 scripts/run_live_retrieval_eval.sh   # commit retrieval_recall_live.json
```

**Estimated effort:** 1–2 dev-days (mostly ingest runtime + tuning if live recall misses).
