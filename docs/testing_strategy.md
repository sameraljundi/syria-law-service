# Testing strategy — Syrian Legal AI

Technical architecture for **what we test, how layers stack, and how API vs browser journeys relate.**

Operational cadence (when to run): [`operations/operations_manual.md`](operations/operations_manual.md)

---

## 1. Purpose and scope

**In scope**

- Config/schema correctness (YAML roles, domain detection)
- Offline retrieval fusion (mock labels, ~250 cases)
- Live retrieval recall (Qdrant + embed)
- Full orchestrator E2E (intent, tools, agents, answers, latency)
- Browser path (SSE parsing, DOM, extraction/sources, RTL, sessions)
- Weekly agent eval and feedback sampling

**Deferred**

- RAGAS-style faithfulness / citation-accuracy scoring
- Embedding model A/B on domain data
- Token streaming regression (envelope cache is covered indirectly)

---

## 2. Quality pyramid (TMB tiers)

```mermaid
flowchart TB
  tier0[Tier0_Offline_smoke]
  tier1[Tier1_Live_retrieval]
  tier2[Tier2_Dual_journey]
  tier3[Tier3_Weekly_prod_signal]
  tier0 --> tier1 --> tier2 --> tier3
```

| Tier | What it measures | Typical time | Stack |
|------|------------------|--------------|-------|
| **0** | Mock fusion + profile routing | Seconds | None |
| **1** | Live Qdrant recall@5 by query class | Minutes | Postgres, Qdrant, orchestrator, Ollama embed |
| **2** | Full E2E query (API + browser paths) | Tens of minutes × 2 | Tier 1 + Ollama LLM + frontend :5173 |
| **3** | Live agent eval + feedback → labels | Weekly | Full stack + optional DB |

**Callout:** Tier 0 recall@5 = **1.0** only validates mocks. Live baseline is ~**0.73** in [`tests/baselines/retrieval_recall_live.json`](../tests/baselines/retrieval_recall_live.json).

Orchestrator: [`scripts/tmb_loop.py`](../scripts/tmb_loop.py)

---

## 3. Tier 2: dual journey paths

Two runners share the same case list and validation rules. **Neither replaces the other.**

| Path | Entry | Transport | Report | Unique guarantees |
|------|-------|-----------|--------|-------------------|
| **API** | `tests/test_query_journey.py` | `POST /query` JSON (httpx) | `test_results.json` | Backend routing, tools, latency without UI |
| **Browser** | `frontend/e2e/journey.spec.js` | UI → `POST /api/query` SSE | `frontend_test_results.json` | SSE client, DOM, extraction panel, RTL, session continuity |

```mermaid
flowchart TB
  cases[journey_cases.json]
  cases --> api[test_query_journey.py]
  cases --> pw[Playwright_journey.spec.js]
  api --> httpx["POST /query"]
  pw --> ui["Svelte /en or /ar"]
  ui --> sse["POST /api/query SSE"]
  httpx --> orch[Orchestrator]
  sse --> orch
  shared[journey_validation.py] --> apiReport[test_results.json]
  shared --> uiReport[frontend_test_results.json]
  apiReport --> gates[p95 + refinement gates]
  uiReport --> gates
```

### When API passes but browser fails

| Symptom | Likely cause | Where to look |
|---------|--------------|---------------|
| UI error banner | SSE parse / fetch failure | Playwright trace, `dom.system_error` in capture |
| Empty answer in UI | Stream ended before content event | `e2e/captures/*.json` → `sse_events` |
| Extraction panel missing | DOM render / `details` not populated | Compare SSE `extraction` vs `extraction_step_count` |
| RTL wrong | `dir` not set on markdown | `dom.markdown_dir` in capture |
| Multi-turn broken | Session / `thread_id` not reused | CAT 8 cases; same browser page per session |

### Test-only SSE payload

When `JOURNEY_UI_TEST=1`, orchestrator adds `journey_assert` to the main SSE event (ignored by production UI). Playwright captures it for shared validation via [`scripts/validate_frontend_report.py`](../scripts/validate_frontend_report.py).

---

## 4. Layers below Tier 2

| Layer | Script | Baseline / output |
|-------|--------|-------------------|
| Schema config | `tests/test_schema_config.py` | — |
| Domain config | `tests/test_domain_config.py` | — |
| Manifest roles | `ingestion/etl_pipeline.py --validate-schema` | — |
| Offline labels | `tests/test_refinement_hybrid.py --eval-labels` | `tests/baselines/retrieval_recall.json` |
| Live labels | `--eval-labels --live` | `tests/baselines/retrieval_recall_live.json` |
| Agent eval | `scripts/run_agent_eval.py` | `output/agent_eval_report.json` |
| TMB wrapper | `scripts/tmb_loop.py --tier N` | `output/tmb_report.json` |

---

## 5. Shared fixtures and validation

| Asset | Role |
|-------|------|
| [`tests/journey_validation.py`](../tests/journey_validation.py) | `TestCase`, `validate_orchestrator_response`, `build_journey_trace`, `validate_ui_dom` |
| [`tests/fixtures/journey_cases.json`](../tests/fixtures/journey_cases.json) | Exported cases for Playwright (`scripts/export_journey_cases.py`) |
| [`tests/golden_cases_expanded.py`](../tests/golden_cases_expanded.py) | CAT 10–21 expanded cases |

Case categories **CAT 1–9** (core) plus **CAT 10–21** (depth): legal Arabic/English, business guides, cross-domain, bilingual, amended laws, multi-turn memory, edge cases, tax/labor/property/investment/compliance/sector guides.

---

## 6. CI matrix

| Workflow | Layers | Reports |
|----------|--------|---------|
| [`journey.yml`](../.github/workflows/journey.yml) | Schema tests + **API journey** + **browser journey** + Tier 0 | `test_results.json`, `frontend_test_results.json` |
| [`retrieval-live-eval.yml`](../.github/workflows/retrieval-live-eval.yml) | Tier 1 | live recall baseline |
| [`agent-eval-weekly.yml`](../.github/workflows/agent-eval-weekly.yml) | Tier 0 + Tier 3 | `agent_eval_report.json` |

PR job runs **both** journey paths sequentially (shared warm stack). Timeout: 720 minutes.

---

## 7. Local developer workflows

| Change type | Run first | Run before merge |
|-------------|-----------|------------------|
| Config / profile / ingest | `tmb_loop.py --tier 0` then `--tier 1` | + API journey |
| Backend planner / executor | API journey (`--failed-only` to iterate) | + browser if SSE/UI touched |
| Frontend only | `cd frontend && npm run test:e2e` (subset via `--limit` on API or `FAILED_ONLY=1`) | Full browser journey |
| Full pre-merge | `tmb_loop.py --tier all` | Both journey paths + gates |

```bash
# API (headless, fast iteration)
PYTHONPATH=backend QUERY_JOURNEY_TIMEOUT=300 python3 tests/test_query_journey.py

# Browser (stack + frontend required; COMPOSE_FILE avoids override --reload)
JOURNEY_UI_TEST=1 COMPOSE_FILE=docker-compose.yml docker compose up -d postgres qdrant orchestrator frontend
python3 scripts/export_journey_cases.py
cd frontend && npm run test:e2e
python3 scripts/validate_frontend_report.py frontend/e2e/captures -o frontend_test_results.json
python3 scripts/check_journey_p95.py frontend_test_results.json
```

---

## 8. Artifacts and debugging

| File | Path | Use |
|------|------|-----|
| `test_results.json` | repo root | API journey pass/fail + `journey` trace |
| `frontend_test_results.json` | repo root | Browser journey after validation |
| `frontend/e2e/captures/*.json` | per-case raw | SSE events + DOM snapshot |
| Playwright trace | CI artifact on failure | Step replay |
| `output/tmb_failures.json` | TMB loop | Bucketed retrieval failures |

**API failure:** `results[].failed` + `journey.executed_steps` — see [operations manual §4](operations/operations_manual.md#4-query-journey-analysis).

**Browser failure:** Playwright HTML report + capture JSON; re-run with `FAILED_ONLY=1 npm run test:e2e:failed`.

---

## 9. Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `PYTHONPATH` | — | Set to `backend` for eval scripts |
| `ORCHESTRATOR_URL` | `http://localhost:8010` | API journey |
| `QUERY_JOURNEY_TIMEOUT` | `300` | Per-query seconds (API + browser) |
| `P95_ENFORCE` | `1` | Set `0` locally on flaky Ollama |
| `JOURNEY_UI_TEST` | `0` | `1` adds `journey_assert` to SSE |
| `FAILED_ONLY` | — | `1` reruns failed cases (browser) |
| `PLAYWRIGHT_BASE_URL` | `http://localhost:5173` | Browser journey |

---

## 10. Baseline promotion

| Baseline | When to update |
|----------|----------------|
| `retrieval_recall.json` | Fixture or offline fusion logic change |
| `retrieval_recall_live.json` | Verified live corpus/tuning improvement only |
| `p95_latency.json` | Stable hosted LLM; not local Ollama variance |

Never promote live or p95 baselines on flaky local Ollama runs.

---

## 11. Adding new test cases

1. Add case to `build_test_cases()` in [`tests/journey_validation.py`](../tests/journey_validation.py) (or `golden_cases_expanded.py`).
2. Re-export: `python3 scripts/export_journey_cases.py`.
3. If retrieval-related, add row to [`tests/fixtures/retrieval_labels_v2.json`](../tests/fixtures/retrieval_labels_v2.json).
4. See [retrieval_tuning.md — failure-driven CAT expansion](retrieval_tuning.md#failure-driven-cat-expansion).

---

## 12. Related docs

- [Operations manual](operations/operations_manual.md) — cadence and quick commands
- [TMB loop](operations/tmb_loop.md) — measure/build detail
- [Runbook](operations/runbook.md) — weekly/monthly checklist
- [Retrieval tuning](retrieval_tuning.md) — fusion and labels
- [SLOs](slos.md) — production targets
