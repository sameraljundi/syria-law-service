# Syrian Legal AI — Orchestrator Layer

## Stack (no Neo4j)
| Service    | Role                        | Port  |
|------------|-----------------------------|-------|
| postgres   | Law graph + session data    | 5432  |
| qdrant     | Vector search (RAG)         | 6333  |
| orchestrator | FastAPI orchestrator      | 8010  |
| LM Studio  | LLM (Mac host)              | 1234  |
| Ollama     | LLM fallback (Mac host)     | 11434 |
| mem0       | Long-term memory (Mac host) | 7437  |

## Quick Start
```bash
# 1. Start stack
docker compose -f docker-compose.yml -f docker-compose.override.yml up orchestrator --build

# 2. Health check
curl http://localhost:8010/health

# 3. Test a query
curl -s -X POST http://localhost:8010/query \
  -H "Content-Type: application/json" \
  -d '{"query": "ما هو القانون رقم ١٠ لعام ٢٠١٨؟", "persona": "lawyer"}' \
  | python3 -m json.tool

# 4. Run tests
pip install pytest
pytest tests/test_orchestrator.py -v
```

## File layout
```
src/
  orchestrator/
    schemas.py            — Pydantic contracts (LawNode, Persona, Intent, answers)
    guardrails.py         — Scope-aware invariants (legal + investment)
    llm_client.py         — LM Studio primary / Ollama fallback
    mem0_client.py        — Long-term session memory (localhost:7437)
    intent_router.py      — keyword heuristic → LLM fallback classifier
    planner.py            — Deterministic plan per intent
    executor.py           — Step runner (tools + agent stubs)
    agent_orchestrator.py — Main entrypoint: route→plan→execute→guardrail
  tools/
    pg_law_lookup.py      — Postgres full-text law search
    rag_search.py         — Qdrant vector search (Nomic embeddings)
  main.py                 — FastAPI app (/health, /query)
tests/
  test_orchestrator.py    — 16 pytest tests (router + planner + guardrails)
docker-compose.override.yml
requirements-orchestrator.txt
```

## Next wiring steps
1. `executor.py _agent_dispatch()` → replace stubs with real Qwen LLM calls via `llm_client`
2. `executor.py _investment_catalog()` → point to your `opportunities.json` / DB table
3. `guardrails.py MockCorpus` → replace with `PostgresCorpus` reading the `laws` table
