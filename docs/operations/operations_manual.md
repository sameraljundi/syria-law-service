# Operations manual — Syrian Legal AI

Operator hub for **what to run, when, and where to look when something fails.**

Deep dives (link, do not duplicate here):

| Doc | Topic |
|-----|--------|
| [testing_strategy.md](../testing_strategy.md) | **Testing architecture** — tiers, dual journey paths, CI matrix |
| [tmb_loop.md](tmb_loop.md) | Test–Measure–Build loop detail |
| [runbook.md](runbook.md) | Weekly/monthly cadence quick commands |
| [retrieval_tuning.md](../retrieval_tuning.md) | Fusion weights, query classes, labels |
| [production_hosting.md](production_hosting.md) | Deploy, containers, Vercel/Render |
| [rag_architect_followups.md](rag_architect_followups.md) | Done vs open RAG checklist |
| [final_architecture_v2.1.md](../../final_architecture_v2.1.md) | Architecture + folder guide |

---

## 1. Quality layers (TMB tiers)

Four layers stack from fast offline smoke to weekly production signal.

```mermaid
flowchart TB
  tier0[Tier0_Offline_smoke]
  tier1[Tier1_Live_retrieval]
  tier2[Tier2_Query_journey_E2E]
  tier3[Tier3_Weekly_prod_signal]
  tier0 --> tier1 --> tier2 --> tier3
```

| Tier | What it measures | Typical time | Stack required |
|------|------------------|--------------|----------------|
| **0** | Mock fusion + profile routing (offline labels, agent eval smoke) | Seconds | None |
| **1** | Real Qdrant hybrid search — recall@5 by query class | Minutes | Postgres, Qdrant, orchestrator, **Ollama embed** |
| **2** | Full E2E `/query` — intent, tools, agents, answers, latency | Tens of minutes | Tier 1 + **Ollama LLM** |
| **3** | Live agent eval + feedback → label candidates | Weekly | Full stack + optional DB for feedback |

**Important:** Tier **0** at recall@5 = **1.0** only means fusion math and mocks pass. Live baseline is ~**0.73** in [`tests/baselines/retrieval_recall_live.json`](../../tests/baselines/retrieval_recall_live.json). Always run Tier **1+** after retrieval/config/ingest work.

Orchestrator: [`scripts/tmb_loop.py`](../../scripts/tmb_loop.py) wraps all tiers.

---

## 2. Quick reference — commands by situation

Set `PYTHONPATH=backend` for all Python eval commands.

| Situation | Command | Stack |
|-----------|---------|-------|
| After any small edit | `python3 scripts/tmb_loop.py --tier 0` | None |
| After config / profile / ingest | `python3 scripts/tmb_loop.py --tier 0` then `--tier 1` | Qdrant + embed + orchestrator |
| After planner / executor / answers | `P95_ENFORCE=0 python3 scripts/tmb_loop.py --tier 2` | Full stack + LLM |
| Both retrieval + agent code | `P95_ENFORCE=0 python3 scripts/tmb_loop.py --tier all` | Full stack |
| Iterate on journey failures only | `P95_ENFORCE=0 python3 tests/test_query_journey.py --failed-only` | Full stack |
| Weekly ops (local or CI) | `python3 scripts/tmb_loop.py --tier weekly` | Full stack for Tier 1–3 parts |
| Optional auto config patch | `python3 scripts/tmb_loop.py --tier 1 --max-iters 3 --apply-config` | Tier 1 stack |

### Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `PYTHONPATH` | — | Set to `backend` for eval imports |
| `P95_ENFORCE` | `1` | Set `0` locally (Ollama latency noisy); `1` in stable CI/hosted LLM |
| `QUERY_JOURNEY_TIMEOUT` | `300` | Per-query timeout in journey suite (seconds) |
| `ORCHESTRATOR_URL` | `http://localhost:8010` | Journey test target |
| `QDRANT_URL` | `http://localhost:6333` | Live retrieval eval |
| `OLLAMA_BASE_URL` | `http://host.docker.internal:11434` | Embeddings + LLM from Docker |

### Start local stack

```bash
docker compose up -d postgres qdrant orchestrator
# Ollama on host for embed + LLM
curl -sf http://localhost:8010/health
# Full Phase 1 staging gate: bash scripts/deploy/phase1_staging.sh
```

---

## 3. Change-type playbooks

### A. Config / profile / ingest changes

**Typical files touched**

| Area | Paths |
|------|--------|
| Retrieval profiles / fusion | `config/retrieval_profiles.yaml`, `config/domain_detection.yaml` |
| Graph triggers | `config/graph_triggers.yaml` |
| Refinement budgets | `config/refinement_policies.yaml` |
| Agent policies | `config/agent_tool_policies.yaml` |
| Trusted facts | `config/trusted_facts.json` |
| Tenant | `config/tenant_access.yaml` |
| Labels (offline eval) | `tests/fixtures/retrieval_labels_v2.json`, `tests/baselines/retrieval_recall.json` |
| Ingest / vectors / PG | `ingestion/etl_pipeline.py`, manifests, `ingestion/sync_laws_to_pg.py`, `ingestion/business_guides_ingest.py` |

**Steps**

1. If manifests or vectors changed — **P0 re-embed** (see [§9](#9-p0-prerequisites--data-freshness)).
2. `python3 scripts/tmb_loop.py --tier 0`
3. `python3 scripts/tmb_loop.py --tier 1` (stack up)
4. On failure: read `output/tmb_failures.json` — fix `profile` in YAML; `data` needs ingest, not YAML.
5. Optional: `--apply-config` on Tier 1 for safe demote/boost patches.
6. Promote live baseline only after verified improvement (see [§6](#6-retrieval--agent-eval)).

**Usually skip** full journey (Tier 2) unless you also changed answer/light-format paths.

### B. Planner / executor / answer-quality changes

**Typical files touched**

| Area | Paths |
|------|--------|
| Plans / routing | `backend/orchestrator/planner.py`, `intent_router.py` |
| Execution / agents | `backend/orchestrator/executor.py`, `agent_orchestrator.py` |
| Refinement | `backend/orchestrator/refinement_loop.py` |
| Guardrails / light answers | `backend/orchestrator/guardrails.py` |
| Cache / LLM routing | `backend/orchestrator/cache.py`, `llm_client.py` |
| API / SSE | `backend/main_orchestrator.py` |
| Frontend | `frontend/src/routes/[lang]/+page.svelte`, `agentStore.js` |
| Journey expectations | `tests/test_query_journey.py` |

**Steps**

1. `python3 scripts/tmb_loop.py --tier 0`
2. `P95_ENFORCE=0 python3 scripts/tmb_loop.py --tier 2` (or `--failed-only` via journey script)
3. If RAG/plan shape changed: also run Tier 1.
4. Inspect `test_results.json` and `scripts/analyze_refinement.py` output.

### Side-by-side

| | Config / profile / ingest | Planner / executor / answers |
|--|---------------------------|------------------------------|
| **Primary tier** | 1 (live retrieval) | 2 (query journey) |
| **Secondary tier** | 0 | 0 + optionally 1 |
| **Must re-embed?** | Yes, if vectors/PG changed | No (unless you re-embedded) |
| **Key metric** | Live recall@5 (~0.73 floor) | Journey pass rate (103/103) |
| **Main artifact** | `output/tmb_failures.json` | `test_results.json` |
| **`--apply-config`** | Useful on Tier 1 | Rarely — mostly code/human |

---

## 4. Query journey analysis

Query journey is **TMB Tier 2** — two complementary paths on PR. Full architecture: [`testing_strategy.md`](../testing_strategy.md).

| Path | Runner | Transport | Report |
|------|--------|-----------|--------|
| **API** | [`tests/test_query_journey.py`](../../tests/test_query_journey.py) | `POST /query` JSON | `test_results.json` |
| **Browser** | [`frontend/e2e/journey.spec.js`](../../frontend/e2e/journey.spec.js) | UI → `POST /api/query` SSE | `frontend_test_results.json` |

### Components

| Component | Role |
|-----------|------|
| [`tests/journey_validation.py`](../../tests/journey_validation.py) | Shared pass/fail rules for both paths |
| [`tests/fixtures/journey_cases.json`](../../tests/fixtures/journey_cases.json) | Exported case list (~104 cases) |
| [`scripts/export_journey_cases.py`](../../scripts/export_journey_cases.py) | Regenerate fixture from Python cases |
| [`scripts/validate_frontend_report.py`](../../scripts/validate_frontend_report.py) | Validate Playwright captures → report |
| [`scripts/check_journey_p95.py`](../../scripts/check_journey_p95.py) | 100% pass rate + p95 vs baseline |
| [`scripts/check_journey_refinement.py`](../../scripts/check_journey_refinement.py) | CAT 7 graph/facts, guide round limits |
| [`scripts/analyze_refinement.py`](../../scripts/analyze_refinement.py) | Wasteful refinement rounds |
| [`tests/query_journey_fixes.txt`](../../tests/query_journey_fixes.txt) | Historical root-cause log |

### Run

```bash
# API path (fast headless)
P95_ENFORCE=0 QUERY_JOURNEY_TIMEOUT=300 python3 tests/test_query_journey.py
P95_ENFORCE=0 python3 tests/test_query_journey.py --failed-only

# Browser path (requires frontend :5173 + orchestrator :8010, JOURNEY_UI_TEST=1)
python3 scripts/export_journey_cases.py
cd frontend && npm run test:e2e
cd .. && python3 scripts/validate_frontend_report.py frontend/e2e/captures -o frontend_test_results.json

# Rerun failed browser cases only
cd frontend && FAILED_ONLY=1 npm run test:e2e:failed

# TMB wrapper (API path + gates)
P95_ENFORCE=0 PYTHONPATH=backend python3 scripts/tmb_loop.py --tier 2
```

### How to read a failure

1. Open `test_results.json` → find `results[]` where `"ok": false`.
2. Check `failed` (human-readable reasons) and `journey`:
   - `executed_steps` — tools and agents actually run
   - `planned_steps` — planner output
   - `client_response.elapsed_ms` — total latency
   - `graph_facts`, `refinement_rounds` (when present)
3. Cross-check category in `category` / `test_name` (e.g. CAT 7 = status/graph).

### UI counterpart — “How this answer was built”

In production, the frontend shows an **extraction** panel per message (`extraction` SSE from orchestrator). Same idea as journey tracing: one query in the browser vs batch in CI.

| | Query journey (CI/dev) | UI extraction panel |
|--|------------------------|---------------------|
| Scope | ~103 labeled cases | Every user query |
| Output | `test_results.json` | Collapsed panel on each answer |
| Purpose | Regression gate | Transparency / debug |

---

## 5. TMB loop (summary)

Wrapper: [`scripts/tmb_loop.py`](../../scripts/tmb_loop.py)  
Diagnosis: [`scripts/tmb_diagnose.py`](../../scripts/tmb_diagnose.py)

**Outputs**

| File | Contents |
|------|----------|
| `output/tmb_report.json` | Tier metrics, iteration history, pass/fail |
| `output/tmb_failures.json` | Classified failures with bucket + evidence |

**Failure buckets**

| Bucket | Meaning | Auto-fix (`--apply-config`) |
|--------|---------|-------------------------------|
| `profile` | Wrong doc in top-k / customs mis-rank | Demote CUSTOMS, boost sparse, prefer TAX_EVASION |
| `data` | Expected ID absent from corpus | **needs_human** — ingest |
| `intent` | Journey intent mismatch | **needs_human** — router/planner code |
| `graph` | Missing graph tool / facts | Add pattern in `graph_triggers.yaml` |
| `refine` | Wasteful refinement rounds | Lower `max_rounds` in `refinement_policies.yaml` |
| `human` | Answer quality / empty body | Trusted-fact stub only (needs curation) |

Auto-build **never** edits Python — only config YAML/JSON. Patches use `*.tmb.bak` backups and revert if metrics worsen.

Full detail: [tmb_loop.md](tmb_loop.md).

---

## 6. Retrieval and agent eval

### Retrieval (labeled hybrid search)

| Eval | Command | Mode | Baseline |
|------|---------|------|----------|
| Offline labels | `PYTHONPATH=backend python3 tests/test_refinement_hybrid.py --eval-labels --check-baseline` | Mock fusion | `tests/baselines/retrieval_recall.json` |
| Live labels | `... --eval-labels --live --check-baseline` | Qdrant + embed | `tests/baselines/retrieval_recall_live.json` |
| RRF sweep | `... --eval-labels --sweep-k` | Offline A/B | — |
| Write offline baseline | `... --eval-labels --write-baseline` | After fixture/fusion change | — |
| Write live baseline | `... --eval-labels --live --write-baseline` | After verified live win | — |

Fixtures: [`tests/fixtures/retrieval_labels_v2.json`](../../tests/fixtures/retrieval_labels_v2.json) (~247 cases).

### Agent eval

| Eval | Command | Output |
|------|---------|--------|
| Offline | `PYTHONPATH=backend python3 scripts/run_agent_eval.py --min-accuracy 0.8` | `output/agent_eval_report.json` |
| Live | `... run_agent_eval.py --live` | Accuracy, latency, tokens |
| Optional judge | `... --judge` | Weekly only — costly |

Fixtures: [`tests/fixtures/agent_eval_cases.json`](../../tests/fixtures/agent_eval_cases.json).

### Promote baseline rules

- **Never** promote after a flaky local Ollama run.
- **Live** `--write-baseline` only when recall@5 **increases** (or within −2% with better ndcg / fewer hard-neg failures).
- **Offline** baseline when mocks or fusion logic change intentionally.
- **Journey p95** baseline only on stable hosted LLM CI, not local Ollama noise.

---

## 7. CI vs manual — your involvement

### Runs automatically

| Workflow | What runs | When |
|----------|-----------|------|
| [`.github/workflows/journey.yml`](../../.github/workflows/journey.yml) | Full journey + TMB Tier 0 | Every PR |
| [`.github/workflows/retrieval-live-eval.yml`](../../.github/workflows/retrieval-live-eval.yml) | TMB Tier 1 live retrieval | Weekly (Mon 06:00 UTC) |
| [`.github/workflows/agent-eval-weekly.yml`](../../.github/workflows/agent-eval-weekly.yml) | Tier 0 + feedback sampling | Weekly |

**You do nothing** unless CI fails — then download artifacts (`test_results`, `tmb_report.json`).

### You must do manually

| Task | When |
|------|------|
| P0 re-embed after manifest sanitize / ingest | Before trusting Tier 1 |
| Keep stack up (Docker + Ollama) | Tier 1+ local runs |
| Read `output/tmb_failures.json` / `test_results.json` | On any Tier 1/2 fail |
| Fix `needs_human` buckets (data, intent, LLM quality) | Cannot auto-patch |
| Promote live baseline | After verified improvement only |
| Full journey before merge | After major planner/executor changes (if not waiting on CI) |

### What you usually skip

- Tier 0 before every commit (CI covers PRs).
- Tier 1 on pure frontend copy changes.
- Full 103-case journey on every iteration (`--failed-only` is enough).

---

## 8. Artifacts index

| File | Written by | Use |
|------|------------|-----|
| `test_results.json` | `test_query_journey.py` | E2E pass/fail, per-query `journey` trace |
| `output/tmb_report.json` | `tmb_loop.py` | Tier metrics, iteration history |
| `output/tmb_failures.json` | `tmb_loop.py` | Bucket + evidence for fixes |
| `output/agent_eval_report.json` | `run_agent_eval.py` | Accuracy, latency, tokens by class |
| `tests/fixtures/feedback_eval_candidates.json` | `feedback_to_eval.py` | Weekly thumbs-down samples for labeling |
| `tests/baselines/retrieval_recall.json` | `--write-baseline` offline | CI fusion gate |
| `tests/baselines/retrieval_recall_live.json` | `--write-baseline` live | Live recall floor |
| `tests/baselines/p95_latency.json` | Manual update | Journey latency gate |

`test_results.json` and `output/` are gitignored — copy from CI artifacts or local runs.

---

## 9. P0 prerequisites and data freshness

Before Tier 1 is trustworthy, vectors and PG must match sanitized manifests:

```bash
python3 ingestion/etl_pipeline.py --incremental
python3 ingestion/business_guides_ingest.py
python3 ingestion/sync_laws_to_pg.py --incremental
```

Optional after biz manifest work:

```bash
FORCE_RETRANSLATE=1 OLLAMA_MODEL=aya:8b python3 data/translate_biz_manifest.py
# then re-ingest guides
```

See also: [`data/REMINDER_AFTER_TRANSLATION.md`](../../data/REMINDER_AFTER_TRANSLATION.md), [rag_architect_followups.md](rag_architect_followups.md).

---

## 10. Cadence

### Every pull request (automated)

- Journey suite + TMB Tier 0 ([`journey.yml`](../../.github/workflows/journey.yml))
- On failure: download `test_results` artifact; inspect `journey.executed_steps`, `refinement_rounds`

### After local changes (developer)

| Change type | Run |
|-------------|-----|
| Config / ingest | Tier 0 → Tier 1 |
| Planner / executor / UI answers | Tier 0 → Tier 2 |
| Both | `P95_ENFORCE=0 tmb_loop.py --tier all` |

### Weekly

1. Review failed PR journey artifacts; spot-check CAT 7 (`graph_facts`, graph tools).
2. Live retrieval eval (CI or local Tier 1).
3. Agent eval + feedback: `feedback_to_eval.py`.
4. Alias suggestions on journey failures:
   ```bash
   python3 scripts/weekly_alias_suggestions.py
   ```
5. Scan `corpus_may_lack_specific_guidance` in journey `response_warnings`.

### Monthly

1. **Audit export**
   ```bash
   python3 scripts/export_audit_monthly.py --from YYYY-MM-01 --to YYYY-MM-DD --format csv
   ```
2. **Refinement stop mining**
   ```bash
   python3 scripts/analyze_refinement_stops.py test_results.json --out exports/refinement_stops.csv
   ```
3. **PG catalog sync** (after manifest updates)
   ```bash
   python3 ingestion/sync_laws_to_pg.py --incremental
   python3 ingestion/etl_pipeline.py --validate-schema
   ```
4. **Live baseline review** — promote only if recall improved.
5. Governance checklist: [`docs/governance/audit_review.md`](../governance/audit_review.md).

More copy-paste commands: [runbook.md](runbook.md).

---

## 11. Red flags

| Signal | Likely cause | Action |
|--------|--------------|--------|
| Tier 0 green, Tier 1 red | Stale vectors or bad profiles | P0 re-embed; check `tmb_failures.json` top_doc_ids |
| CAT 7 journey failures | Graph / status / alias | `graph_triggers.yaml`, PG status, planner graph steps |
| `customs` in top-1 for tax evasion | Profile demote missing | `retrieval_profiles.yaml` or `--apply-config` |
| `no_new_hits` in refinement CSV | Corpus gap | Aliases, ingest — not more refinement rounds |
| Live recall@5 drops >10% vs baseline | ETL/Qdrant drift | Re-run ingest; RRF sweep; do not promote baseline |
| Spike in `query_misses` per tenant | ACL / tier filter | `tenant_access.yaml`, `scripts/tenant_access_check.py` |
| Journey timeout failures | Ollama slow | Raise `QUERY_JOURNEY_TIMEOUT`; use `P95_ENFORCE=0` locally |
| Wasteful refinement rate high | Budget too loose | `refinement_policies.yaml`; `analyze_refinement.py` |

---

## 12. Scripts index

| Script | Purpose |
|--------|---------|
| `scripts/tmb_loop.py` | Tiered measure / diagnose / optional config patch |
| `scripts/tmb_diagnose.py` | Failure bucket classification (used by TMB) |
| `scripts/run_agent_eval.py` | Multi-dim agent eval |
| `scripts/analyze_refinement.py` | Wasteful refinement from `test_results.json` |
| `scripts/analyze_refinement_stops.py` | Refinement stop reasons CSV |
| `scripts/check_journey_p95.py` | Pass rate + p95 gate |
| `scripts/check_journey_refinement.py` | Graph/refinement journey rules |
| `scripts/feedback_to_eval.py` | Sample negative feedback into label candidates |
| `scripts/weekly_alias_suggestions.py` | Alias hints from journey failures |
| `scripts/export_audit_monthly.py` | Audit / feedback export |
| `scripts/check_journey_p95.py` | Latency regression vs baseline |
| `scripts/sanitize_manifest_cjk.py` | Manifest hygiene |
| `scripts/validate_retrieval_ids.py` | Retrieval ID validation |

Tests:

| Test | Purpose |
|------|---------|
| `tests/test_refinement_hybrid.py` | Offline/live labeled retrieval eval |
| `tests/test_query_journey.py` | E2E journey suite |
| `tests/test_schema_config.py` | Schema config unit tests |

---

## 13. Related documentation

- [TMB loop detail](tmb_loop.md)
- [Runbook cadence](runbook.md)
- [Retrieval tuning](../retrieval_tuning.md)
- [Production hosting](production_hosting.md)
- [RAG follow-ups checklist](rag_architect_followups.md)
- [Architecture v2.3](../../final_architecture_v2.1.md)
- [SLOs](../slos.md)
- [Governance audit review](../governance/audit_review.md)
- [Incident playbooks](../governance/incident_playbooks.md)
