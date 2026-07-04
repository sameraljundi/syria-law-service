# Stack B (legacy `:8000` backend) — archived

The LangGraph stack under `backend/app/` is **deprecated**. Production uses orchestrator **:8010** only.

## Status

- `docker-compose.yml`: `backend` service uses profile `legacy` (not started by default)
- Portable RAG pieces extracted to `backend/tools/` (rerank, case_law, alias_resolver)
- Eval profile may still import `backend.app` until fully migrated

## Do not

- Point frontend at `:8000` for new features
- Add production dependencies on `backend/app/agents/graph.py`

## Migration reference

See `final_architecture_v2.1.md` and `docs/slos.md`.
