```markdown
# Syrian Legal AI — System Architecture

> **Version:** 2.1 · **Last updated:** July 1, 2026
> Covers ingestion, vector storage, retrieval routing, orchestration, conversational memory, and the agentic self-correction loop.

### System status (July 2026)

| Stack | Port | Role | Status |
|---|---|---|---|
| **Stack A — Orchestrator** | 8010 | Multi-agent RAG, `/query`, `/api/query` SSE | **Primary** — all legal query traffic |
| **Stack B — Backend** | 8000 | Session/auth/CRUD, LangGraph legacy `/api/query` | **Transitional** — auth only for frontend |
| **Ingestion** | — | `ingestion/` at repo root (not `backend/ingestion/`) | Active |
| **Retrieval** | — | `tools/rag_search.py` → Qdrant HTTP API (no SDK in orchestrator) | Live on Stack A |
| **Ingest router** | — | `ingestion/retrieval_router.py` | Standalone scripts / eval |

**Verified ingest (June 2026):** `business_guides` — 7 documents, 297 chunks/points. `sovereign_legal_nodes` — ~33k legislation + case-law points.

---

## Table of Contents

1. [High-Level Overview](#1-high-level-overview)
2. [Repository Structure](#2-repository-structure)
3. [Infrastructure Stack](#3-infrastructure-stack)
4. [Data Ingestion Pipeline](#4-data-ingestion-pipeline)
5. [Vector Storage Schema](#5-vector-storage-schema)
6. [Retrieval & Routing Layer](#6-retrieval--routing-layer)
7. [Orchestrator Architecture](#7-orchestrator-architecture)
8. [Conversational Memory](#8-conversational-memory)
9. [API Surface](#9-api-surface)
10. [Frontend Integration](#10-frontend-integration)
11. [Evaluation Framework](#11-evaluation-framework)
12. [Data-Quality Pipeline (2026)](#12-data-quality-pipeline-2026)
13. [Future Work — Agentic Self-Correction Loop](#13-future-work--agentic-self-correction-loop)

---

## 1. High-Level Overview

The Syrian Legal AI is a bilingual (Arabic/English) Retrieval-Augmented Generation (RAG) system that answers legal and investment questions grounded exclusively in primary Syrian legal sources. The architecture separates concerns into four independently deployable layers:

```
┌─────────────────────────────────────────────────────────────────┐
│                        CLIENT LAYER                             │
│          React/SvelteKit frontend  ·  REST API consumers        │
└────────────────────────────┬────────────────────────────────────┘
                             │  HTTP / SSE
┌────────────────────────────▼────────────────────────────────────┐
│                     ORCHESTRATOR LAYER                          │
│    FastAPI (port 8010)  ·  intent routing  ·  multi-agent loop  │
│    ALLaM Arabic prose  ·  guardrails  ·  conversational memory  │
└──────────────┬──────────────────────────┬───────────────────────┘
               │ vector search             │ structured queries
┌──────────────▼───────────┐  ┌───────────▼───────────────────────┐
│      RETRIEVAL LAYER     │  │         PERSISTENCE LAYER          │
│  Qdrant (port 6333)      │  │  PostgreSQL (port 5432)            │
│  · sovereign_legal_nodes │  │  · user sessions                   │
│  · business_guides       │  │  · conversation history            │
└──────────────┬───────────┘  │  · opportunity index               │
               │              └───────────────────────────────────┘
┌──────────────▼───────────────────────────────────────────────────┐
│                       INGEST LAYER                               │
│  etl_pipeline.py  ·  business_guides_ingest.py  ·  BGE-M3       │
│  2,305 legislation  ·  80 decrees 2026  ·  case law  ·  7 PDFs  │
└──────────────────────────────────────────────────────────────────┘
```

**Key design decisions:**

- **No hallucination by construction** — every answer is traceable to a specific Qdrant point with `document_id`, `article_number`, and `source_file` in the payload.
- **Bilingual at the vector level** — Arabic and English text are combined in a single embedding (`Arabic: {text_ar}\nEnglish: {text_en}`) so cross-lingual queries work without translation.
- **Two collection separation** — legal sources (`sovereign_legal_nodes`) and operational guides (`business_guides`) are stored independently. A routing layer decides which to query per request.
- **Idempotent ingest** — all points use deterministic `uuid5` IDs; re-running ingest never creates duplicates.
- **Two-model bilingual output** — ALLaM generates Arabic prose; qwen2.5 wraps it into a structured JSON envelope with English translation.

---

## 2. Repository Structure

```
syrian-legal-ai/
├── backend/                    ← Python backend (Docker context)
│   ├── main.py                 ← FastAPI backend (port 8000) — session/auth/CRUD (transitional)
│   ├── main_orchestrator.py    ← Multi-agent orchestrator (port 8010) — primary query path
│   ├── app/                    ← Stack B LangGraph agents (transitional)
│   ├── orchestrator/
│   │   ├── agent_orchestrator.py  ← handle_query() entry point
│   │   ├── intent_router.py       ← Intent classification
│   │   ├── planner.py             ← Intent → Plan (ordered agent steps)
│   │   ├── executor.py            ← Agent dispatch + two-step OutputFormatterAgent
│   │   ├── guardrails.py          ← Schema validation + envelope builders
│   │   ├── llm_client.py          ← LLM routing (ALLaM / qwen2.5)
│   │   ├── schemas.py             ← Pydantic models
│   │   └── mem0_client.py         ← Mem0 memory client
│   ├── tools/
│   │   ├── collection_router.py   ← Dual-collection keyword routing (live)
│   │   ├── pg_law_lookup.py       ← PostgreSQL law search tool
│   │   └── rag_search.py          ← Qdrant dual-collection RAG search (live)
│   ├── Dockerfile
│   ├── Dockerfile.orchestrator
│   └── requirements.txt
├── ingestion/                  ← Active ingest code (repo root, not under backend/)
│   ├── etl_pipeline.py         ← Core ingest engine (legislation + case law)
│   ├── pipeline.py             ← Case law + official sources ingest
│   ├── business_guides_ingest.py ← Sector guides → business_guides collection
│   ├── retrieval_router.py     ← Standalone dual-collection router for scripts
│   └── pack_updater.py         ← Thematic packs auto-refresh
├── frontend/                   ← SvelteKit / React frontend (port 5173)
├── scripts/
│   ├── ingest_all.sh
│   ├── adapt_syrian_memory_2026.py
│   ├── translate_case_principles.py
│   ├── enrich_aliases.py
│   ├── fix_2026_files.py
│   └── build_official_sources_manifest.py
├── migrations/
│   ├── 001_create_laws_table.sql
│   └── 002_create_opportunities_table.sql
├── data/
│   ├── legislation_master.json
│   ├── syrian_memory_2026.json
│   ├── case_law_manifest.json
│   ├── sync_state.json
│   ├── raw/
│   └── thematic/
└── docker-compose.yml
```

---

## 3. Infrastructure Stack

### Services

| Service | Image / Build | Port | Role |
|---|---|---|---|
| `backend` | `./backend` | 8000 | FastAPI REST API, session auth, CRUD |
| `orchestrator` | `./backend` (Dockerfile.orchestrator) | 8010 | Multi-agent RAG pipeline, LLM synthesis, memory |
| `frontend` | `./frontend` | 5173 | SvelteKit UI — points to orchestrator:8010 |
| `qdrant` | `qdrant/qdrant:latest` | 6333 | Vector database (two collections) |
| `postgres` | `postgres:15-alpine` | 5432 | Relational store (sessions, history, law corpus) |
| `ollama` | `ollama/ollama:latest` | 11434 | Local LLM inference (qwen2.5, BGE-M3) |
| `ingestion` | `./backend` (profile: ingest) | — | One-off ingest runner |
| `eval` | `./backend` (Dockerfile.eval) | — | Ragas evaluation runner (profile: eval) |
| `db-migrate` | `postgres:15-alpine` | — | Runs SQL migrations on startup |

### LLM Configuration

The system uses two LLM backends:

```
# Structured output + JSON envelopes
LLM_BASE_URL=http://host.docker.internal:11434/v1   ← qwen2.5 via Ollama
LLM_MODEL=qwen2.5:7b

# Arabic prose generation
ALLAM_BASE_URL=http://host.docker.internal:1234/v1   ← ALLaM via LM Studio
ALLAM_MODEL=ALLaM-7B-Instruct-v1
```

Running Ollama natively on macOS (outside Docker) offloads inference to Apple Metal, reducing Docker memory pressure. ALLaM runs via LM Studio on the same host.

---

## 4. Data Ingestion Pipeline

### 4.1 Corpus Overview

| Source | Documents | Format | Collection |
|---|---|---|---|
| Legislation master (1920–2025) | 2,305 laws & decrees | JSON manifest + PDF/HTML/RTF/TXT | `sovereign_legal_nodes` |
| Syrian Memory 2026 | 80 decrees | `results-2026.json` → adapted manifest | `sovereign_legal_nodes` |
| Court of Cassation (General Assembly) | ~N judgments | `case_law_manifest.json` | `sovereign_legal_nodes` |
| Investor sector guides | 7 PDFs | Fixed-size chunks | `business_guides` |

### 4.2 Ingest Entrypoint

```bash
docker compose run --rm -e QDRANT_URL=http://qdrant:6333 ingestion bash scripts/ingest_all.sh
```

### 4.3 Text Extraction

`read_file()` in `etl_pipeline.py` handles multi-format extraction:

| Format | Library | Post-processing |
|---|---|---|
| `.pdf` | PyMuPDF (`fitz`) | `_normalize_ar()` |
| `.html` / `.htm` | BeautifulSoup | `_normalize_ar()`, `_strip_html()` |
| `.rtf` | Custom regex stripper | `_normalize_ar()`, `_strip_rtf()` |
| `.txt` | Native `open()` | `_normalize_ar()` |

**Arabic normalization** (`_normalize_ar`) performs four operations:

1. **NFKC normalization** — folds Arabic Presentation Forms back to standard Unicode Arabic.
2. **BiDi control stripping** — removes `U+200E`, `U+200F`, `U+202A`–`U+202E`.
3. **Tatweel removal** — strips kashida (`U+0640`).
4. **Arabic-Indic digit normalization** — maps `٠١٢٣٤٥٦٧٨٩` to ASCII `0–9`.

### 4.4 Article Chunking Strategy

Three Arabic article detection patterns applied in priority order:

1. **Parliament OCR pattern** — `)N( المادة`
2. **Standard parenthesized** — `(N) المادة`
3. **Adjacent number** — `المادة N`

Fallback: fixed-size chunks (1200 chars, 150 overlap) when fewer than 3 article boundaries detected.

### 4.5 Bilingual Alignment

Arabic and English chunks are paired by article number. Each point embeds:

```
{title_en} | {reference} | {title_ar} | {keywords} | {topics}
Arabic: {content_ar}
English: {content_en}
```

### 4.6 Incremental Ingestion

`data/sync_state.json` tracks MD5 hashes of processed documents. Only changed documents are re-processed on `--incremental` runs.

---

## 5. Vector Storage Schema

### 5.1 Collection: `sovereign_legal_nodes`

**Config:** 1024-dimensional cosine similarity (BGE-M3)

Key payload fields: `document_type`, `document_id`, `title_en`, `title_ar`, `law_number`, `year`, `domain`, `status`, `article_number`, `text_arabic`, `text_english`, `keywords`, `topics`, `thematic_tags`, `summary_en`, `summary_ar`, `query_aliases`, `amended_by`, `superseded_by`.

**Point ID:** `uuid5(NAMESPACE_DNS, "{canonical_id}_{article_number}")` — deterministic, collision-free.

### 5.2 Collection: `business_guides`

**Config:** 1024-dimensional cosine similarity

Key payload fields: `document_type` (always `"sector_guide"`), `doc_id`, `title_en`, `sector`, `domain`, `source_file`, `chunk_id`, `text_english`, `text_arabic`.

---

## 6. Retrieval & Routing Layer

**Live path (Stack A):** `backend/tools/rag_search.py` with `backend/tools/collection_router.py` — HTTP calls to the Qdrant service (`QDRANT_URL`). The orchestrator image does not bundle `qdrant-client`; vector DB health is checked on port 6333 directly.

**Standalone / scripts:** `ingestion/retrieval_router.py` — same routing logic, local BGE-M3 embeddings via `etl_pipeline.get_model()`.

### 6.1 Routing Logic

| Legal score | Business score | Collections searched |
|---|---|---|
| > 0 | 0 | `sovereign_legal_nodes` only |
| 0 | > 0 | `business_guides` only |
| > 0 | > 0 | Both |
| 0 | 0 | Both (ambiguous default) |

### 6.2 Optional Qdrant Filters

```python
results = retrieve(
    "penalty for tax evasion",
    legal_filter={"domain": "tax", "status": "in_force"},
    score_threshold=0.40,
)
```

---

## 7. Orchestrator Architecture

### 7.1 Overview

`main_orchestrator.py` (FastAPI, port 8010) is the central intelligence layer. As of June 2026, it has been rebuilt from a single-pass RAG pipeline into a **multi-agent agentic loop** with self-correction, typed guardrails, and a two-step bilingual output formatter.

### 7.2 Agent Pipeline

```
User query (Arabic or English)
        │
        ▼
Stage 0: Out-of-scope / short-query guard
    ↓ is_out_of_scope() → early return for crypto, Lebanese law, etc.
    ↓ is_short_query()  → prompt for more detail if ≤ 2 words

Stage 1: Intent Routing & Language Mode Resolution (intent_router.py & planner.py)
    ↓ classify → Intent enum
    ↓ detect LanguageMode (AR, EN, BILINGUAL, INVESTOR_AR_EN) based on query language mix and target interface language
    ↓ carry language_mode in Plan context (step_id: 0 intermediate results) without mutating request model

Stage 2: Plan Generation (planner.py)
    ↓ intent + persona + language_mode → ordered Plan of agent steps
    ↓ insert lightweight ImpactCheckAgent step for investment and compliance plans

Stage 3: Plan Execution & Impact-Check (executor.py)
    ↓ for each step:
        ├── tool call (pg_law_lookup / rag_search / investment_catalog / mem0_query)
        ├── ImpactCheckAgent metadata evaluation (fast=True, checks English availability status)
        └── agent dispatch → llm_client.structured_output()

Stage 4: Guardrails (guardrails.py)
    ↓ validate_final_output() → typed envelope
    ↓ builds legal/investment envelope using resolved language_mode (forces ar/en banners/disclaimers)

Stage 5: Response
    ↓ OrchestratorResponse { intent, raw_output, safe_output, warnings, intermediate }
```

### 7.3 Agent Roster

| Agent | Role | Output Schema |
|---|---|---|
| `LawGraphAgent` | Selects relevant Syrian laws from Qdrant | `{ selected_laws, coverage_note }` |
| `LegalResearchAgent` | Retrieves and synthesizes statutory articles | `{ sections, global_law_refs, is_legal_advice, warnings }` |
| `ImpactCheckAgent` | Evaluation of translation availability and query impact | `{ language_mode_confirmed, document_availability, short_impact_summary }` |
| `InvestmentAdvisorAgent` | Investment opportunities and regulatory requirements | `{ sections, global_law_refs, global_risk_level, disclaimers }` |
| `MemoryAgent` | Summarizes prior session context from Mem0 | `{ memory_context }` |
| `CitationGuardAgent` | Validates citations, fixes guardrail violations | `{ is_valid, issues, corrected_output }` |
| `OutputFormatterAgent` | Mode-aware output formatter | `{ answer_ar, answer_en, summary_ar, summary_en, law_refs_display }` |

### 7.4 Mode-Aware Output Formatting (OutputFormatterAgent)

The `OutputFormatterAgent` branches cleanly by `LanguageMode` to avoid redundant LLM calls and VRAM model-swapping thrashing:

- **`LanguageMode.EN` (English only):**
  Skips the ALLaM Arabic prose step entirely. Directly calls Qwen in English to synthesize the response.
- **`LanguageMode.AR` (Arabic only):**
  Calls ALLaM (or Qwen fallback) for Arabic prose, then wraps it in a JSON envelope with `answer_en` set to empty. Skips English translation.
- **`LanguageMode.BILINGUAL` / `INVESTOR_AR_EN`:**
  Executes the two-step bilingual flow:
  1. **Step 1 — ALLaM (Arabic prose):**
     - `force_json=False, slow=True` -> routed to ALLaM.
     - `_sanitize_arabic()` cleans non-Arabic codepoint artifacts.
  2. **Step 2 — qwen2.5 (Bilingual JSON envelope):**
     - Translates Arabic prose to English and formats the final envelope containing both languages.
   ↓ legal intents    → LegalAnswer
    ↓ investment intents → InvestmentAnswer

**Bilingual flow detail:**

```
Step 1 — ALLaM (Arabic prose)
    ↓ force_json=False, slow=True → routed to ALLaM endpoint
    ↓ per-persona Arabic system prompt:
      "يجب أن تكتب إجابتك كاملةً بالعربية الفصحى فقط.
       لا تستخدم أي لغة أخرى إطلاقاً."
    ↓ _sanitize_arabic() strips non-Arabic codepoints
      (Chinese/Latin hallucination artifact of quantized ALLaM)
    ↓ fallback: if sanitized result < 40 chars → retry with qwen2.5

Step 2 — qwen2.5 (JSON envelope)
    ↓ force_json=True → never routed to ALLaM
    ↓ receives ar_answer verbatim
    ↓ produces: { answer_ar, answer_en, primary_language,
                  summary_ar, summary_en, persona_note, law_refs_display }
```

**Arabic sanitizer regex:**

```python
_NON_ARABIC = re.compile(
    r"[^\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"
    r"\s\d\.\،\؛\؟\!\:\-\(\)\[\]\"\'\/\n\,]"
)
```

### 7.5 Per-Persona Arabic System Prompts

| Persona | Instruction style |
|---|---|
| `lawyer` | Formal legal Arabic, cite article numbers explicitly |
| `tax_advisor` | Precise tax law references, cite law numbers |
| `sme_owner` | Practical steps, costs, timelines in plain language |
| `ngo` | Humanitarian/rights framing |
| `investor` | Opportunity/risk framing with next steps |
| `sovereign_fund` | Macro risk analysis, executive summary style |
| `general` | Clear and accessible, no legalese |

### 7.6 Guardrails Layer

`guardrails.py` validates every final output before the API response.

**Legal envelope** (`LegalAnswer`):
- `is_legal_advice` must always be `False`
- `disclaimer` auto-injected
- `global_law_refs` deduplicated by `law_id`

**Investment envelope** (`InvestmentAnswer`):
- `disclaimers` list required (auto-injected if missing)
- `global_risk_level` coerced via `_coerce_risk()` — handles 20+ LLM-generated variants (`"elevated"`, `"very high risk"`, `"critical"`, `"severe"`, `"extreme"`) → `InvestmentRiskLevel` enum
- `MEGA`/`SOVEREIGN` opportunities cannot have `LOW` risk level
- `UNKNOWN` risk auto-promoted to `MEDIUM`

**Pre-coercion** (`_normalize_risk_in_dict`) runs before envelope building to prevent retry loops on invalid risk strings.

### 7.7 LLM Routing (llm_client.py)

| Call type | `force_json` | `slow` | Routed to | Purpose |
|---|---|---|---|---|
| Arabic prose | `False` | `True` | ALLaM (LM Studio) | Free-form Arabic generation |
| Structured output | `True` | `False` | qwen2.5 (Ollama) | JSON envelopes, agent outputs |
| Embeddings | — | — | Ollama `api/embeddings` | BGE-M3 compatible |

### 7.8 Environment Configuration

| Variable | Default | Description |
|---|---|---|
| `LLM_BASE_URL` | `http://host.docker.internal:11434/v1` | qwen2.5 endpoint |
| `ALLAM_BASE_URL` | `http://host.docker.internal:1234/v1` | ALLaM endpoint |
| `LLM_MODEL` | `qwen2.5:7b` | Structured output model |
| `ALLAM_MODEL` | `ALLaM-7B-Instruct-v1` | Arabic prose model |
| `QDRANT_URL` | `http://qdrant:6333` | Qdrant endpoint |
| `POSTGRES_URL` | — | PostgreSQL DSN |
| `MEM0_BASE_URL` | `http://host.docker.internal:7437` | Mem0 memory service |
| `OPPORTUNITIES_JSON` | `data/opportunities.json` | Investment opportunity catalog |

---

## 8. Conversational Memory

Two-tier memory architecture:

### Tier 1: Short-Term (PostgreSQL)

Every turn persisted to `conversation_history`. Last N turns injected into prompt for pronoun resolution and multi-turn reasoning.

### Tier 2: Long-Term (Mem0)

Persistent user-level facts extracted and retrieved semantically:
- Profession and jurisdiction
- Previously referenced laws
- Language and style preferences

### Memory Flow

```
Incoming query
    │
    ▼
Mem0.search(query, user_id)          → user facts (Tier 2)
    │
    ▼
PostgreSQL.get_history(session_id)   → recent turns (Tier 1)
    │
    ▼
Prompt: [MEMORY] + [HISTORY] + [CONTEXT] + [QUERY]
    │
    ▼
LLM response
    │
    ▼
PostgreSQL.save_turn()   → Tier 1 update
Mem0.add()               → Tier 2 update
```

---

## 9. API Surface

### Backend (port 8000) — `main.py`

Session management and CRUD only. No legal query traffic.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/auth/google` | Google OAuth login |
| `GET` | `/auth/session` | Current session |
| `GET` | `/laws` | Paginated law index |
| `GET` | `/laws/{canonical_id}` | Law detail + articles |
| `GET` | `/opportunities` | Investment opportunity index |
| `POST` | `/opportunities` | Create opportunity |
| `GET` | `/health` | Health check |

### Orchestrator (port 8010) — `main_orchestrator.py`

All legal query traffic routes here.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/query` | Multi-agent RAG → `OrchestratorResponse` JSON |
| `POST` | `/api/query` | SSE shim — emits wire-compatible stream for frontend |
| `GET` | `/api/sessions/{user_id}` | Session stub for frontend startup |
| `GET` | `/health` | Health check |

**SSE wire format** (`/api/query`):

```
data: {"node": "init",           "status": "Session started",   "content": "", "thread_id": "...", "user_id": "..."}
data: {"node": "supervisor",     "status": "Routing query...",  "content": ""}
data: {"node": "legal_research", "status": "Draft Complete",    "content": "<answer>", "translation_quality": {...}, "sources": [...]}
data: {"node": "END",            "status": "Execution Complete","content": ""}
```

**Translation quality tiers:**

| Tier | Condition | Banner shown |
|---|---|---|
| `full` | `answer_en` populated | "TRANSLATION QUALITY: ARABIC WITH MACHINE JURISPRUDENCE" |
| `partial` | `answer_en` empty | "English statutory text is only partially available" |

---

## 10. Frontend Integration

The SvelteKit frontend (port 5173) communicates with:
- **Orchestrator (port 8010)** — all legal queries via `/api/query` SSE stream
- **Backend (port 8000)** — session management only

**docker-compose.yml frontend service:**

```yaml
frontend:
    build:
      context: ./frontend
    ports:
      - "5173:5173"
    environment:
      - PUBLIC_API_URL=http://orchestrator:8010
      - VITE_PUBLIC_API_URL=http://localhost:8010
    depends_on:
      - orchestrator
    networks:
      - sovereign_net
```

The frontend was migrated from port 8000 to 8010 with zero frontend code changes — the orchestrator's `/api/query` SSE shim emits the identical wire format the frontend was already consuming.

---

## 11. Evaluation Framework

```bash
docker compose run --rm --profile eval eval python eval/ragas_eval.py
```

**Metrics:** `faithfulness`, `answer_relevancy`, `context_precision`, `context_recall`

**Test suite** (`test_suite.py`) — 42 queries covering:
- Arabic legal queries (tax, labor, investment, property)
- English legal queries
- Mixed Arabic/English queries
- Out-of-scope queries (cryptocurrency, Lebanese law)
- Short/ambiguous queries
- Multi-turn session queries

Baseline scores (June 30, 2026): `4/42 passed`, `avg_score 0.513`. Primary failure modes: `guardrail_violation` on empty law refs (corpus sparsity), timeouts on mixed-language queries, empty body on investment intents.

---

## 12. Data-Quality Pipeline (2026)

In June 2026 the corpus was extended with 80 decrees from the post-transition Syrian government.

### Issues Found & Fixed

| Issue | Root Cause | Fix |
|---|---|---|
| Hex `canonical_id` | MongoDB ObjectId from scraper | `fix_2026_ids.py` |
| `domain = "tax"` on ~1,322 non-tax entries | Incorrect default in adapter | `enrich_aliases.py --re-ingest` |
| Missing `files` field | Parliament entries have no PDF | `fix_2026_files.py` |
| Missing `law_number` | Scraper didn't extract from title | `enrich_aliases.py` |
| Missing `query_aliases` | Not generated for 2026 batch | `enrich_aliases.py` |

### Domain Re-Classification Result

| Domain | Before | After |
|---|---|---|
| administrative | 271 | 1,180 |
| general | 180 | 589 |
| **tax** | **1,322** | **108** |
| infrastructure | 58 | 101 |
| criminal | 33 | 62 |

---

## 13. Future Work — Agentic Self-Correction Loop

### Proposed Loop

```
User query
    │
    ▼
┌──────────────────────────────────────────────────────────┐
│              AGENT LOOP (max 3 iterations)               │
│                                                          │
│  ┌──────────┐   ┌──────────┐   ┌─────────────────────┐  │
│  │ Retrieve │ → │Synthesize│ → │  Self-Verify (LLM)  │  │
│  └──────────┘   └──────────┘   └──────────┬──────────┘  │
│       ↑                                   │             │
│       └─────── REFINE(new_queries) ───────┘             │
└──────────────────────────────────────────────────────────┘
    │
    ▼
Final verified answer + confidence score
```

### Confidence Score

```python
confidence = (
    0.4 * avg_retrieval_score
  + 0.3 * (1 - unsupported_claim_ratio)
  + 0.3 * coverage_ratio
)
```

Answers below `0.6` show: *"This answer may be incomplete. Consider consulting a licensed legal professional."*

### Tool-Augmented Agent (Longer Term)

| Tool | Description |
|---|---|
| `search_legal_corpus` | Vector search (implemented) |
| `get_article_by_id` | Direct Qdrant lookup by `document_id` + `article_number` |
| `get_amendment_chain` | Follow `amended_by` / `supersedes` links |
| `search_case_law` | Filter to `document_type: case_law` only |
| `check_law_status` | Return current status + amendment history |

---

*This document is maintained alongside the codebase. Update it whenever a service, agent, schema, or routing rule changes.*
content = '''# Syrian Legal AI — Architecture Update Note

Date: June 30, 2026
Status: Draft for sync into ARCHITECTUREV2.1.md

## Current state

- Stack A is the primary production-facing orchestration path on port 8010.
- Stack B remains present on port 8000 and should be treated as transitional until consolidation is complete.
- Active ingestion code lives in top-level `ingestion/`, not `backend/ingestion/`.
- `ingestion/retrieval_router.py` exists, but it is not part of the live Stack A execution path.
- Stack B utility tools (`roi_calculator.py`, `tax_calculator.py`, `kyc_generator.py`, `formation_stepper.py`, `pdf_generator.py`) are candidates for later consolidation into Stack A, but no deletion should happen yet.

## Recommended architecture document changes

---

*This document is maintained alongside the codebase. Update it whenever a service, agent, schema, or routing rule changes.*
---
Here is the final architecture update block to reflect the changes from this session. It captures the dual-collection retrieval flow, the mixed-query synthesis behavior, the 8010 orchestrator path, and the domain-filter fix for investment intent.[1][2]

## Updated architecture status

- `sovereignlegalnodes` remains the legal corpus for statutes, decrees, and judgments.[1]
- `businessguides` remains the separate business/investment guide corpus.[1]
- The router now supports dual-collection retrieval for mixed or ambiguous queries, and the live orchestrator path uses collection-aware tagging during synthesis.[2][3]
- Mixed queries can now produce explicit dual sections: `Legal Basis` and `Practical Steps`.[2]
- `domain="investment"` is now treated as a planner intent label, not a legal-corpus filter, so it no longer suppresses legal hits.[2]

## Key routing rule

- Legal-only queries search `sovereignlegalnodes`.[1]
- Business-only queries search `businessguides`.[1]
- Mixed or ambiguous queries search both.[1]
- Legal domain filters are applied only for real legal-corpus domains such as tax, administrative, criminal, labor, property, commercial, and financial.[2]

## Orchestrator behavior

- The orchestrator on port 8010 is the live query path.[1]
- The executor already buckets `rag_search` hits by collection, but now the synthesis path should surface both legal and guide content explicitly when both are present.[3][4]
- There is no separate supervisor consolidating legal and business sources; consolidation happens in the existing agent pipeline.[4][3]

## Document note to add

Add this sentence to the architecture under retrieval/routing or orchestration:

“Investment intent labels are used for planning, but legal collection filters are applied only for real legal domains; mixed legal/business queries are routed to both collections and may synthesize a dual-section answer.”[2][1]

## What to treat as finalized

- Business guide ingest is complete and verified.[5]
- Dual-collection retrieval is live.[2]
- Mixed-query dual-section synthesis is working.[2]
- The 8000/8010 confusion should now be documented as resolved in favor of 8010 for query/RAG traffic.[1]

---