---
name: Optimize heavy advisory path
overview: ""
todos:
  - id: adv-catalog-passthrough
    content: Tool-only pass-through for investment_catalog (no advisor LLM on catalog step)
    status: completed
  - id: adv-collapse-plan
    content: Collapse investment/compliance heavy plans to tools + single advisor LLM
    status: completed
  - id: adv-envelope-format
    content: Advisor returns ready envelope; formatter skips rewrite when complete
    status: completed
  - id: adv-citation-gate
    content: CitationGuard only when law_refs missing
    status: completed
  - id: adv-tests-verify
    content: Update unit tests + live curl sample for advisory latency
    status: completed
isProject: false
---

# Optimize heavy advisory path

## Current state

Light/status paths are already fast (~2–10s). **Heavy advisory** still runs many sequential LLM calls.

Investment heavy plan today ([`planner.py`](backend/orchestrator/planner.py) L395–404):

```mermaid
flowchart LR
  PG[pg_law_lookup tool-only]
  RAG[LegalResearchAgent plus rag LLM]
  Cat[InvestmentAdvisor plus catalog LLM]
  Impact[ImpactCheckAgent LLM]
  Adv[InvestmentAdvisor again LLM]
  Cite[CitationGuardAgent LLM]
  Fmt[OutputFormatterAgent LLM]
  PG --> RAG --> Cat --> Impact --> Adv --> Cite --> Fmt
```

Typical cost on local Ollama (from prior journey stats): **~100–170s**, of which tools are &lt;1s. Compliance heavy is similar (research + ImpactCheck + Advisor + CitationGuard + format).

Duplicate work:

- **InvestmentAdvisorAgent runs twice** (once with catalog tool, once for “advisory + risk”).
- **LegalResearch** synthesizes, then **Advisor** re-synthesizes, then **Formatter** rewrites again.
- **ImpactCheck** is a full LLM for language/impact metadata that could be a rule or a field on the advisor output.
- **CitationGuard** often re-validates refs already present on RAG hits.

---

## Target shape (one synthesis LLM)

```mermaid
flowchart LR
  Tools[pg plus rag tools only]
  Adv[Single AdvisoryAgent LLM]
  Out[Envelope pass-through or cheap format]
  Tools --> Adv --> Out
```

| Step | Role | LLM? |
|------|------|------|
| `pg_law_lookup` | Catalog match | No (already tool-only) |
| `rag_search` via `RetrievalPassAgent` | Prefetch hits | No |
| `investment_catalog` | Load cards | No (tool-only pass-through) |
| **AdvisoryAgent** (new or merged) | One structured answer: body, risks, law_refs, impact flags | **Yes (1 call)** |
| Output | Use agent envelope; skip full formatter rewrite | No / optional light |

**Expected:** advisory p50 **~15–35s** on current Ollama (one 7B call with capped context), vs **100–170s** today. Quality stays advisory-grade because the single call still does synthesis + risk + refs.

---

## Implementation (phased)

### Phase 1 — Collapse plan steps (highest ROI, same models)

**1A. Tool-only catalog step** in [`executor.py`](backend/orchestrator/executor.py)

- Mirror LawGraph pass-through: when tool is `investment_catalog`, return `{opportunities, skip_llm: true}` without calling InvestmentAdvisor LLM.

**1B. Single advisory step** in [`planner.py`](backend/orchestrator/planner.py)

Replace investment heavy base with:

```text
pg_law_lookup → rag_search (skip_synthesis) → investment_catalog (tool-only)
  → InvestmentAdvisorAgent (no tool; payload includes prior tool results)
  → format (light / pass-through if advisor already returns answer_*)
```

Remove separate `ImpactCheckAgent` and second `InvestmentAdvisorAgent` steps.

**1C. Advisor prompt absorbs impact + risk**

- Extend `InvestmentAdvisorAgent` system prompt / output schema to include: `answer_en` / `answer_ar` (or `sections`), `risk_level`, `law_refs_display`, optional `language_mode_confirmed` / short impact note.
- Cap input: reuse existing retrieval truncate (`RETRIEVAL_CTX_TOP_K` / `RETRIEVAL_CTX_MAX_CHARS`); pass catalog cards as short JSON (ids + titles only).

**1D. Skip formatter rewrite when envelope is complete**

- In `_dispatch_output_formatter`: if prior agent_result already has `answer_en` or `answer_ar` and `law_refs_display`, return it with disclaimer only (no second LLM)—same idea as `light_format`, flag e.g. `ready_envelope: true` from advisor.

**1E. Compliance heavy** — same pattern:

```text
pg → rag (skip_synthesis) → Compliance/Advisor single LLM → envelope pass-through
```

Drop ImpactCheck + separate CitationGuard when `law_refs_display` is non-empty (already partially gated).

### Phase 2 — CitationGuard only when needed

- Keep CitationGuard **only** if advisor returns empty `law_refs_display` or `needs_citation_check: true`.
- Default advisory path: **0 CitationGuard LLM**.

### Phase 3 — Infra / UX (optional, no plan-shape change)

| Lever | Effect |
|-------|--------|
| Faster model for advisory only (`LLM_MODEL_ADVISORY` or `fast=True` path) | Cuts the remaining single-call latency |
| Semantic cache on `/query` for identical advisory questions | Near-instant repeats |
| Stream tokens to UI | Feels faster even if wall clock similar |
| GPU / cloud LLM for production | Biggest absolute speedup |

Phase 3 is optional; Phase 1 alone should move advisory out of the 130–170s band.

---

## Files to touch

- [`backend/orchestrator/planner.py`](backend/orchestrator/planner.py) — investment + compliance heavy plans
- [`backend/orchestrator/executor.py`](backend/orchestrator/executor.py) — catalog pass-through, advisor envelope, formatter short-circuit
- [`tests/test_orchestrator.py`](tests/test_orchestrator.py) — expect fewer steps / no double advisor; catalog still present as tool
- [`tests/query_journey_fixes.txt`](tests/query_journey_fixes.txt) — note advisory collapse

No schema/migration. No change to light/status paths.

---

## Verification

1. Unit: investment query `"What investment opportunities exist in agriculture?"` → tools include `pg_law_lookup`, `rag_search`, `investment_catalog`; **one** `InvestmentAdvisorAgent`; **no** `ImpactCheckAgent`; no second advisor.
2. Live curl: same query — wall **&lt;40s** on local Ollama (target), `intermediate` shows 1 LLM agent with `duration_ms` dominating.
3. AML: `"What AML obligations apply to Syrian banks?"` — compliance single-synthesis path, still `expect_intent` / journey pass.
4. Regression: status query still ~2s; guide light still no advisory stack.

---

## What not to do

- Do not disable PG or RAG on advisory.
- Do not merge advisory into light_format templates (quality drop for obligations/risk).
- Do not add more agents; only remove/merge.
- Do not block on Phase 3 infra before shipping Phase 1 plan collapse.
