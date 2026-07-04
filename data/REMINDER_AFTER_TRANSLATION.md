# Reminder — after translation or manifest hygiene

**Already done (Sprint 2):** full incremental ETL, PG catalog sync (~2,395 laws), `ENABLE_PG_LAW_LOOKUP=1` compose default, migrations **003 + 005**, live retrieval baseline, CAT 25 journey cases.

After **new** translations or manifest sanitization (CJK/footers), run in order:

## 1. Re-ingest Qdrant (vectors / payloads pick up clean text)

```bash
python3 ingestion/etl_pipeline.py --incremental
# if business guides changed:
python3 ingestion/business_guides_ingest.py
```

Validate retrieval IDs (orchestrator on :8010):

```bash
python3 scripts/validate_retrieval_ids.py
```

## 2. Sync Postgres catalog (if titles/summaries/keywords changed)

```bash
python3 ingestion/sync_laws_to_pg.py --incremental
python3 scripts/verify_pg_sync.py
```

Expected: ~2,300+ rows in `laws` (see manifest `_schema.stats.total_documents`).

## 3. Restart orchestrator (if needed)

Compose already sets `ENABLE_PG_LAW_LOOKUP=1`. Restart after PG sync:

```bash
docker compose -f docker-compose.yml -f docker-compose.override.yml up -d orchestrator
```

## 4. Quality gates

```bash
QUERY_JOURNEY_TIMEOUT=300 PYTHONUNBUFFERED=1 .venv/bin/python3 tests/test_query_journey.py
P95_ENFORCE=0 .venv/bin/python3 scripts/check_journey_p95.py test_results.json
```

## Business guides Arabic (avoid Qwen CJK bleed)

```bash
FORCE_RETRANSLATE=1 OLLAMA_MODEL=aya:8b python3 data/translate_biz_manifest.py
python3 ingestion/business_guides_ingest.py
```

## Manifest hygiene

```bash
python3 scripts/sanitize_manifest_cjk.py --dry-run   # changes=0 means clean
```

**Related:** `final_architecture_v2.1.md` (v2.3), `docs/operations/production_hosting.md`, `tests/query_journey_fixes.txt`.
