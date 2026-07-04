---
name: "Journey latency: advice and implementation plan"
overview: ""
todos:
  - id: a1-alias-docid
    content: Prefer alias/canonical doc_id over guide retrieval hits for graph tools
    status: completed
  - id: a2-tool-only-lawgraph
    content: Skip LawGraphAgent LLM when PG/status/amendment tools return structured data
    status: completed
  - id: a3-status-light-plan
    content: Route status/metadata queries to light stack (no investment advisor chain)
    status: completed
  - id: a4-cheap-formatter
    content: Skip or cap OutputFormatter on light / skip_synthesis plans
    status: completed
  - id: b1-profile-criteria
    content: "Soften select_plan_profile: no auto-heavy on every law ref"
    status: completed
  - id: b2-gate-citation
    content: Gate CitationGuard on light / graph_facts-present plans
    status: completed
  - id: b3-truncate-context
    content: Cap LegalResearch retrieval_context size / top-K chunks
    status: completed
  - id: c1-baselines
    content: Update or env-gate p95 baselines for local Ollama; remeasure sample
    status: completed
isProject: false
---

# Journey latency: advice and implementation plan

## Verdict

**Agree with the newer analysis (103/103, canvas metrics).** Latency is an **LLM plan-shape** problem, not retrieval. Tools are healthy (~7s total); agents burn ~99.9% of wall time.

**Treat the older “42/42 / Deep Research” write-up as partially stale.** Several of its recommendations were correct *before* PG sync and recent planner fixes; following them now would regress quality.

```mermaid
flowchart LR
  subgraph keep [Keep]
    PG[pg_law_lookup after sync]
    Prefetch[RAG prefetch]
    Timing[per-step timing_summary]
  end
  subgraph fix [Fix first]
    AliasDoc[alias over guide doc_id]
    ToolOnly[tool-only LawGraph]
    StatusLight[status light plans]
    SkipFmt[skip/cheap formatter on light]
  end
  subgraph later [Then]
    GateCite[gate CitationGuard]
    TruncCtx[truncate research context]
    Baselines[local p95 baselines]
  end
  keep --> fix --> later
```

---

## What to accept vs reject

| Suggestion | Verdict | Why |
|------------|---------|-----|
| Skip/cheap OutputFormatter on light plans | **Do** | ~50% of agent time (p50 ~27s); biggest lever |
| Tool-only LawGraph when PG/status already answered | **Do** | Today: empty PG skips LLM ([executor.py](backend/orchestrator/executor.py) L737–743), but **hits still run LLM** (~3–5s waste) |
| Status/metadata → light stack (no InvestmentAdvisor ×2) | **Do** | inv18/inv10 are investment heavy 7–9 steps for “amended / الوضع الحالي” |
| Prefer alias `doc_id` over retrieval hit for graph tools | **Do** | Confirmed bug: `_doc_id_from_hits` before alias → `SYR_GUIDE_HANDBOOK` ([planner.py](backend/orchestrator/planner.py) L119–125) |
| Gate CitationGuard on light / high-confidence | **Do** | ~12% wall; light plans already skip it in some paths—extend consistently |
| Truncate LegalResearch context (7k–13k tokens) | **Do** | Second-largest agent cost |
| Reclassify heavy vs light (don’t force heavy on every law ref) | **Do** | `select_plan_profile` forces **heavy** for any law ref and all tax ([planner.py](backend/orchestrator/planner.py) L51–55) |
| Update p95 baselines for local Ollama | **Do (dev)** | Gate fails on latency only; baselines assume ~8–25s |
| **Disable pg_law_lookup** (old advice) | **Reject** | Stale: PG has ~2,395 laws; empty-PG path already skips LLM (~60ms only). Disabling loses catalog/alias wins |
| **Add per-step timing** (old advice) | **Already done** | `timing_summary` has tool_ms / agent_ms / llm_ms / tokens |
| Collapse “double LegalResearch” on guides | **Mostly done** | Guide-only uses `RetrievalPassAgent` + `skip_synthesis`; remaining cost is **OutputFormatter**, not a second research call |
| Cap answer length for guides | **Do (light)** | Helps formatter generation time; implement as max completion / section budget, not a new intent |

---

## Root causes in code (current)

1. **LawGraphAgent LLM on successful PG** — only early-returns when `laws` is empty; structured rows still call `structured_output`.
2. **Graph `doc_id` order wrong** — retrieval hit (often a guide) wins over `resolve_canonical_id`.
3. **Status queries inherit investment heavy plans** — intent=`investment_query` + law ref → heavy → catalog + ImpactCheck + Advisor ×2 + CitationGuard + Formatter.
4. **Light plans still pay full OutputFormatter LLM** — e.g. `register_co_en`: rag ~0ms, formatter ~50s.
5. **Heavy is over-selected** — any `Law N/YYYY` or tax intent forces heavy even for simple article/status asks.

---

## Recommended implementation (phased)

### Phase A — High ROI, low risk (do first)

**A1. Alias-first graph `doc_id`** in [`planner.py`](backend/orchestrator/planner.py) `_maybe_graph_steps`:

- Prefer `resolve_canonical_id(query)` when status/article patterns match.
- Fall back to retrieval hits only if alias misses; **skip** `document_id` values that look like guides (`SYR_GUIDE_*`).

**A2. Tool-only LawGraphAgent** in [`executor.py`](backend/orchestrator/executor.py):

- Extend the existing early-return: if tool is `pg_law_lookup` / `check_law_status` / `get_amendment_chain` / `get_article_by_id` and `tool_result` has structured data, return a pass-through agent result (mirror `RetrievalPassAgent` / `skip_synthesis`) **without** LLM.
- Keep LLM only when you later add multi-law interpretation (optional, not required now).

**A3. Status / metadata light plan** in [`planner.py`](backend/orchestrator/planner.py):

- Detect status queries via existing `status_regex()` from [`graph_config.py`](backend/tools/graph_config.py).
- Plan: `pg_law_lookup?` + graph tools (`check_law_status`, `get_amendment_chain`) → **single** cheap format step (or template NL from `graph_facts`), **no** InvestmentAdvisor / ImpactCheck / CitationGuard / LegalResearch.
- Applies even when intent is `investment_query`.

**A4. Skip OutputFormatter on light plans** when upstream already has displayable content:

- Light + `skip_synthesis` (RetrievalPass): format from top hits + short template / one small LLM with strict max tokens, **or** return retrieval envelope directly if product accepts it.
- Minimum change: light plans use a **format-only** path with capped `max_tokens` (e.g. 400–600) and no full rewrite prompt.

### Phase B — Plan-shape and context

**B1. Soften `select_plan_profile`:**

- Do **not** auto-heavy solely because of a law number.
- Heavy only for: multi-domain / advisory intents (`investment_query` advisory language, `legal_analysis`, `compliance_check` non-status), low retrieval confidence, or explicit “explain / compare / requirements” signals.
- Article-only and status queries → light.

**B2. Gate CitationGuard:**

- Skip when `plan_profile == "light"` or when `graph_facts` already supply status/in_force and `law_refs_display` is non-empty.
- Keep on heavy analytical plans.

**B3. Truncate LegalResearch context** in executor / rag tagging:

- Cap retrieval_context chars / top-K chunks (e.g. top 3, ~2–3k chars).
- Prefer article + summary fields over full page text.

**B4. Answer length budget** for guide/format steps (config or env): max completion tokens by profile.

### Phase C — Baselines and measurement

**C1.** Split latency gate: correctness (pass rate 100%) always fails CI; p95 either:

- uses **local** baselines in `tests/baselines/p95_latency.json` (e.g. guides 60s, default 90s), or
- is `continue-on-error` / env-gated for dev (`P95_ENFORCE=0`).

**C2.** Re-run failed-only + a 10-case latency sample (tax, status, guide light, investment advisory) and compare p50/p95 to canvas baseline (56s / 134s).

---

## Expected impact (realistic)

| Change | Expected effect |
|--------|-----------------|
| A2 tool-only LawGraph | −3–5s on PG-hit paths |
| A3 status light stack | inv18/inv10-class: **130–170s → ~5–15s** (tools + one short format) |
| A4 cheap/skip formatter on light | light p50: **50s → ~5–15s** |
| B1–B2 fewer heavy + no CitationGuard | many law_lookup: **4 LLM → 1–2 LLM** |
| B3 smaller research prompts | heavy research: **24s → ~10–15s** (model-dependent) |

Overall **p50 under ~20–30s** is plausible for most queries on current Ollama; investment *advisory* will stay slower (multiple LLM steps by design) but should leave the 130–170s band for status/metadata.

---

## What not to do

- Do **not** disable `pg_law_lookup` now that the catalog is synced.
- Do **not** add a new `article_lookup` intent unless light-profile rules prove insufficient (prefer profile/plan rules over intent proliferation).
- Do **not** merge CitationGuard into LegalResearch in v1 (larger prompt risk); gate first, merge later if needed.
- Do **not** treat p95 gate failure as a functional regression while on local CPU Ollama.

---

## Suggested build order

1. A1 alias doc_id + A2 tool-only LawGraph (small, correctness + free seconds)
2. A3 status light plan (largest win on worst investment status cases)
3. A4 + B1 light formatter / profile (largest win on median)
4. B2 CitationGuard gate + B3 context truncate
5. C1 baselines + sample remeasure

No schema/migration work. Primary files: [`backend/orchestrator/planner.py`](backend/orchestrator/planner.py), [`backend/orchestrator/executor.py`](backend/orchestrator/executor.py), optionally [`tests/baselines/p95_latency.json`](tests/baselines/p95_latency.json) and a short note in [`tests/query_journey_fixes.txt`](tests/query_journey_fixes.txt).
