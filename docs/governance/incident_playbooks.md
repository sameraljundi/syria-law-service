# Incident playbooks

## Qdrant unavailable

**Symptoms:** Empty RAG hits; degraded PG catalog or static FAQ responses.

**Actions:**
1. Check `/ready` → `qdrant.ok`
2. `docker compose logs qdrant`
3. Orchestrator continues via PG FTS + `data/static_faq.json` when embed works
4. Restore Qdrant; run `ingestion/etl_pipeline.py --incremental` if collection empty

## Ollama / embedding down

**Symptoms:** HTTP 503 on `/query` and `/api/query` with `Retry-After: 60`.

**Actions:**
1. Check `/ready` → `ollama_embed.ok`
2. Verify `OLLAMA_BASE_URL` and `EMBEDDING_MODEL`
3. PG + static FAQ may still serve exact FAQ matches without vector search

## Postgres laws stale

**Symptoms:** Hybrid `sparse_count=0`; law-ref queries miss `SYR_LAW_*` hits.

**Actions:**
1. `python3 scripts/verify_pg_sync.py`
2. `./scripts/run_data_plane_sync.sh`
3. Set `ENABLE_PG_LAW_LOOKUP=1` on orchestrator

## Rate limit spike (429)

**Symptoms:** `Rate limit exceeded` per user or IP.

**Actions:**
1. Identify key: JWT `user_id` or `x-user-id` header vs IP
2. Adjust `RATE_LIMIT_PER_MINUTE` if legitimate burst
3. Block abusive IPs at edge if needed

## Low confidence surge

**Symptoms:** Many `query_misses`; journey failures on retrieval.

**Actions:**
1. Export misses: `scripts/export_audit_monthly.py`
2. Run journey subset: `python3 tests/test_query_journey.py --failed-only`
3. Update aliases and re-ingest
