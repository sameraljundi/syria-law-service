# Syrian Legal AI — System Architecture

> **Version:** 2.0 · **Last updated:** June 2026  
> Covers ingestion, vector storage, retrieval routing, orchestration, conversational memory, and the planned agentic self-correction loop.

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
12. [Future Work — Agentic Self-Correction Loop](#12-future-work--agentic-self-correction-loop)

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
│    FastAPI (port 8010)  ·  query rewrite  ·  intent routing     │
│    re-rank  ·  LLM synthesis  ·  conversational memory          │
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

---

## 2. Repository Structure

```
syrian-legal-ai/
├── backend/                    ← Python backend (Docker context)
│   ├── main.py                 ← FastAPI backend (port 8000)
│   ├── main_orchestrator.py    ← RAG orchestrator (port 8010)
│   ├── ingestion/
│   │   ├── etl_pipeline.py     ← Core ingest engine (legislation + case law)
│   │   ├── pipeline.py         ← Case law + official sources ingest
│   │   ├── business_guides_ingest.py  ← Sector guide ingest (business_guides collection)
│   │   ├── retrieval_router.py ← Dual-collection routing + retrieval
│   │   └── pack_updater.py     ← Thematic packs auto-refresh on ingest
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                   ← SvelteKit / React frontend
├── scripts/
│   ├── ingest_all.sh           ← Full 5-step ingest entrypoint
│   ├── adapt_syrian_memory_2026.py    ← results-2026.json → manifest schema
│   ├── translate_case_principles.py  ← LLM translation of EN case principles → AR
│   └── build_official_sources_manifest.py
├── migrations/
│   ├── 001_create_laws_table.sql
│   └── 002_create_opportunities_table.sql
├── data/
│   ├── legislation_master.json         ← 2,305 laws 1920–2025
│   ├── syrian_memory_2026.json         ← 80 decrees 2026 (generated)
│   ├── case_law_manifest.json          ← Court of Cassation judgments
│   ├── sync_state.json                 ← Incremental ingest state (auto-generated)
│   ├── raw/
│   │   ├── investor Guide English/     ← 7 sector guide PDFs
│   │   └── Syria_law_Parlimant_*/      ← Raw parliament scrape data
│   └── thematic/                       ← Pre-built thematic packs (JSON)
└── docker-compose.yml
```

---

## 3. Infrastructure Stack

### Services

| Service | Image / Build | Port | Role |
|---|---|---|---|
| `backend` | `./backend` | 8000 | FastAPI REST API, session auth, CRUD |
| `orchestrator` | `./backend` | 8010 | RAG pipeline, LLM synthesis, memory |
| `frontend` | `./frontend` | 5173 | SvelteKit UI |
| `qdrant` | `qdrant/qdrant:latest` | 6333 | Vector database (two collections) |
| `postgres` | `postgres:15-alpine` | 5432 | Relational store (sessions, history) |
| `ollama` | `ollama/ollama:latest` | 11434 | Local LLM inference (optional) |
| `ingestion` | `./backend` (profile: ingest) | — | One-off ingest runner |
| `eval` | `./backend` (Dockerfile.eval) | — | Ragas evaluation runner (profile: eval) |
| `db-migrate` | `postgres:15-alpine` | — | Runs SQL migrations on startup |

### LLM Configuration

The system supports two LLM backends selectable via environment variable:

```
LLM_BASE_URL=http://host.docker.internal:11434/v1   ← Ollama on Mac (uses Apple Metal GPU)
LLM_BASE_URL=http://host.docker.internal:1234/v1    ← LM Studio or any OpenAI-compatible API
LLM_MODEL=qwen2.5:7b                                ← Default model
```

Running Ollama natively on macOS (outside Docker) offloads embedding and inference to Apple Metal, dramatically reducing Docker memory pressure. The `BGE-M3` embedding model (1024-dim) requires approximately 2 GB RAM and is loaded lazily at first ingest.

### Compute Device Selection

The ETL pipeline auto-selects the best available device at startup:

```python
if torch.backends.mps.is_available() and os.getenv("FORCE_CPU") != "1":
    device = "mps"     # Apple Silicon — Metal GPU
elif torch.cuda.is_available():
    device = "cuda"    # NVIDIA GPU
else:
    device = "cpu"     # Fallback
```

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

All ingest steps are orchestrated by `scripts/ingest_all.sh`. The recommended invocation is:

```bash
docker compose run --rm -e QDRANT_URL=http://qdrant:6333 ingestion bash scripts/ingest_all.sh
```

The `ingestion` service (profile: `ingest`) has `./scripts`, `./ingestion`, and `./data` all mounted into `/app`. The `backend` service does not mount `scripts/` by default — always use `ingestion` for data operations.

### 4.3 Text Extraction

`read_file()` in `etl_pipeline.py` handles multi-format extraction:

| Format | Library | Post-processing |
|---|---|---|
| `.pdf` | PyMuPDF (`fitz`) | `_normalize_ar()` |
| `.html` / `.htm` | BeautifulSoup (fallback: regex) | `_normalize_ar()`, `_strip_html()` |
| `.rtf` | Custom regex stripper | `_normalize_ar()`, `_strip_rtf()` |
| `.txt` | Native `open()` | `_normalize_ar()` |

**Arabic normalization** (`_normalize_ar`) performs four operations critical for reliable regex matching on Arabic PDFs:

1. **NFKC normalization** — folds Arabic Presentation Forms (`U+FExx`, e.g. `ﻣﺎدة`) back to standard Unicode Arabic (`مادة`). This is the single most important step; broken-font PDFs export ligature codepoints rather than canonical letters.
2. **BiDi control stripping** — removes `U+200E`, `U+200F`, `U+202A`–`U+202E`, `U+2066`–`U+2069`.
3. **Tatweel removal** — strips kashida (`U+0640`) which distorts word boundaries.
4. **Arabic-Indic digit normalization** — maps `٠١٢٣٤٥٦٧٨٩` and `۰۱۲۳۴۵۶۷۸۹` to ASCII `0–9` so article number regexes work uniformly.

### 4.4 Article Chunking Strategy

For legislation, the pipeline attempts **article-level chunking** before falling back to fixed-size chunking.

#### Arabic Article Detection

Three regex patterns are applied in priority order:

1. **Parliament OCR pattern** — `)N( المادة` (reversed parentheses, common in parliament exports): `_AR_PAREN_BEFORE_KW`
2. **Standard parenthesized** — `(N) المادة`: `_AR_PAREN_STD_BEFORE_KW`
3. **Adjacent number** — `المادة N` or `المادة` preceded by a number: `_AR_ARTICLE_KW` + `_NUM_AFTER` / `_NUM_BEFORE`

All three patterns also handle `املادة` (transposed-lam variant from broken-font PDFs where the definite article `ال` is swapped with the following letter).

Detected boundaries are deduplicated (positions within 20 characters of a higher-confidence match are suppressed) and sorted by position. Each article becomes one Qdrant point.

#### Fallback: Fixed-Size Chunking

If fewer than `MIN_ARTICLES = 3` article boundaries are detected (e.g. for non-statutory documents, thematic decrees, or OCR failures), the text is split into overlapping fixed-size chunks:

- Chunk size: `1200` characters
- Overlap: `150` characters
- Keys: `chunk-1`, `chunk-2`, ...

This fallback is also the **only** strategy used for `business_guides` — sector PDFs are procedural, not statutory, so article structure is inappropriate.

### 4.5 Bilingual Alignment

When both Arabic and English source files exist, article chunks are paired by article number:

```
chunks_ar = {1: "المادة 1: ...", 2: "المادة 2: ..."}
chunks_en = {1: "Article 1: ...", 2: "Article 2: ..."}
```

For each key, a single combined embedding is built:

```
{embedding_prefix} | {title_en} | {sector}
Arabic: {content_ar}
English: {content_en}
```

This bilingual concatenation means a query in either language will retrieve the same point. Arabic-only articles (no EN translation) are embedded with `"English translation pending/unavailable."`. An English JSON translation fallback (`_en_translated.json`) is also checked before accepting the placeholder.

### 4.6 Embedding Prefix

Each chunk's embedding text is prepended with a rich metadata prefix built by `_embedding_prefix()`:

```
{title_en} | {reference} | {title_ar} | {keywords} | {topics} | {thematic_tags} | {issue_area} | {subtopic} | {summary_en} | {summary_ar} | {query_aliases}
```

This dramatically improves retrieval on law-name queries (e.g. "investment law 18/2010") because the law's name and aliases appear in every chunk's vector, not just the overview point.

### 4.7 Overview Points

Every document generates an additional **overview point** (keyed `article_number: "overview"`) that embeds the document's full metadata: validity, scope, issuing authority, legislative term, subject classification, thematic tags, summaries, historical context, related legislation, and relevant provisions. Overview points act as "entry points" for document-level queries before diving into article-level chunks.

### 4.8 Article-Level Lifecycle Overrides

The manifest supports per-article status overrides via `article_overrides`:

```json
{
  "canonical_id": "SYR_LAW_INVESTMENT_2007",
  "status": "amended",
  "article_overrides": {
    "5": { "status": "repealed", "amended_by": ["SYR_LAW_INVESTMENT_2021"], "effective_date": "2021-03-01" },
    "12": { "status": "in_force" }
  }
}
```

Each point in Qdrant carries its own `status`, `amended_by`, `effective_date`, and `superseded_by` fields, enabling filtered retrieval that excludes repealed articles at query time.

### 4.9 Incremental Ingest & Sync State

With `--incremental`, the pipeline maintains `data/sync_state.json`:

```json
{
  "last_run": "2026-06-28T12:00:00Z",
  "processed_documents": {
    "SYR_LAW_INVESTMENT_2007": "a3f5c8d2...",  // MD5 of document JSON
    ...
  }
}
```

Only documents whose JSON hash has changed since the last run are re-processed. On completion, `pack_updater.py` is called to refresh any thematic packs that reference the updated documents.

---

## 5. Vector Storage Schema

### 5.1 Collection: `sovereign_legal_nodes`

**Config:** 1024-dimensional cosine similarity (BGE-M3 output dimension)

Every point in the collection shares this payload schema:

| Field | Type | Description |
|---|---|---|
| `document_type` | str | `"legislation"`, `"case_law"`, `"decree"`, `"regulation"`, `"circular"` |
| `document_id` | str | Canonical ID, e.g. `SYR_LAW_INVESTMENT_2007` |
| `title_en` | str | English title |
| `title_ar` | str | Arabic title |
| `law_number` | str | Law number (e.g. `"18"`) |
| `year` | int | Year of promulgation |
| `domain` | str | Legal domain: `"investment"`, `"criminal"`, `"labor"`, etc. |
| `status` | str | `"in_force"`, `"amended"`, `"repealed"`, `"draft"` |
| `article_number` | str | Article number or `"overview"` for document-level points |
| `text_arabic` | str | Arabic article text |
| `text_english` | str | English article text (or placeholder) |
| `keywords` | list[str] | Document-level keywords |
| `version` | int | Schema version (default: 1) |
| `effective_date` | str | ISO 8601 date |
| `amended_by` | list[str] | Canonical IDs of amending laws |
| `supersedes` | str | Canonical ID of superseded law |
| `superseded_by` | str | Canonical ID of superseding law |
| `amendment_note` | str | Human-readable amendment description |
| `topics` | list[str] | Topic classification |
| `issue_area` | str | Issue area classification |
| `subtopic` | str | Subtopic classification |
| `thematic_tags` | list[str] | Thematic tags for pack assignment |
| `summary_en` | str | Document-level summary (English) |
| `summary_ar` | str | Document-level summary (Arabic) |
| `query_aliases` | list[str] | Alternative search strings |
| `related_canonical_ids` | list[str] | Linked documents |
| `parliament_nid` | str | Parliament node ID for provenance |
| `instrument_type` | str | `"law"`, `"decree"`, `"regulation"`, etc. |
| `issuing_authority` | str | `"People's Assembly"`, `"Council of Ministers"`, etc. |
| `scope` | str | `"National"`, `"Regional"`, etc. |

**Point ID:** `uuid5(NAMESPACE_DNS, "{canonical_id}_{article_number}")` — deterministic, collision-free across re-runs.

### 5.2 Collection: `business_guides`

**Config:** 1024-dimensional cosine similarity (same as legal collection)

| Field | Type | Description |
|---|---|---|
| `document_type` | str | Always `"sector_guide"` |
| `doc_id` | str | e.g. `SYR_GUIDE_BANKING` |
| `title_en` | str | Guide title |
| `sector` | str | `"banking"`, `"energy"`, `"real_estate"`, `"telecom"`, `"general"` |
| `domain` | str | `"financial"`, `"infrastructure"`, `"property"`, `"commercial"`, `"investment"` |
| `source_file` | str | PDF filename |
| `chunk_id` | str | Sequential chunk key (`chunk-1`, `chunk-2`, ...) |
| `text_english` | str | Chunk text (English) |
| `text_arabic` | str | Arabic translation (empty until translated) |
| `status` | str | Always `"in_force"` |

---

## 6. Retrieval & Routing Layer

### 6.1 Architecture

The retrieval layer (`ingestion/retrieval_router.py`) is the single entry point for all vector search. It encapsulates collection selection, embedding, search, merging, re-ranking, and context formatting.

```
User query (Arabic or English)
        │
        ▼
  route_query(query)
        │
        ├── legal score > 0, business = 0  →  [sovereign_legal_nodes]
        ├── business score > 0, legal = 0  →  [business_guides]
        └── both > 0, or neither           →  [sovereign_legal_nodes, business_guides]
        │
        ▼
  BGE-M3 encode(query) → 1024-dim vector
        │
        ├── qdrant.search(sovereign_legal_nodes, vector, filter?, threshold=0.35)
        └── qdrant.search(business_guides, vector, threshold=0.35)
        │
        ▼
  Merge results → sort by cosine score → top_k
        │
        ▼
  format_context()  →  labelled blocks for LLM prompt
```

### 6.2 Intent Keyword Scoring

`route_query()` scores the query against two keyword sets:

**Legal keywords (Arabic + English):**
`قانون`, `مادة`, `مرسوم`, `عقوبة`, `محكمة`, `حكم`, `تشريع`, `نظام`, `لائحة`, `قرار`, `دستور`, `عقد`, `التزام`, `حق` / `law`, `article`, `decree`, `penalty`, `court`, `judgment`, `regulation`, `statute`, `legal`, `liable`, `liability`, `rights`, `obligation`, `constitution`, `legislation`, `provision`, `act`, `code`, `section`, `clause`, `offence`, `crime`

**Business keywords (Arabic + English):**
`استثمار`, `ترخيص`, `قطاع`, `شركة`, `بنك`, `عقار`, `نفط`, `غاز`, `كهرباء`, `اتصالات`, `تسجيل`, `إجراء`, `خطوات` / `invest`, `license`, `sector`, `company`, `bank`, `register`, `procedure`, `steps`, `how to`, `setup`, `establish`, `guide`, `handbook`, `banking`, `real estate`, `telecom`, `oil`, `gas`, `electricity`, `business`, `incorporation`, `permit`, `approval`

Routing result:

| Legal score | Business score | Collections searched |
|---|---|---|
| > 0 | 0 | `sovereign_legal_nodes` only |
| 0 | > 0 | `business_guides` only |
| > 0 | > 0 | Both |
| 0 | 0 | Both (ambiguous default) |

### 6.3 Optional Qdrant Filters

When querying `sovereign_legal_nodes`, callers can pass a `legal_filter` dict:

```python
results = retrieve(
    "penalty for tax evasion",
    legal_filter={"domain": "tax", "status": "in_force"},
    score_threshold=0.40,
)
```

This builds a Qdrant `Filter(must=[...FieldCondition...])` to restrict search to in-force tax law articles only, significantly improving precision for domain-specific queries.

### 6.4 Context Formatting

`format_context()` produces labelled, numbered context blocks:

```
[1] [LEGAL — legislation] Investment Law No. 18/2010 — Article 5 (score: 0.872)
يُمنح المستثمر الأجنبي المعاملة ذاتها التي يُمنح...
---
[2] [BUSINESS GUIDE] Banking Sector Investment Guide (banking) (score: 0.741)
To establish a bank branch in Syria, submit Form CB-7 to the Central Bank...
```

Source type tagging in the context block guides the LLM to cite legal sources differently from procedural guides — legal answers reference articles and law numbers, guide answers reference procedural steps.

---

## 7. Orchestrator Architecture

### 7.1 Overview

`main_orchestrator.py`  (FastAPI, port 8010) is the central intelligence layer. It receives user queries, runs a multi-agent RAG pipeline, and returns grounded, bilingual answers. As of June 2026, the orchestrator has been fully rebuilt from a single-pass RAG pipeline into a multi-agent agentic loop with self-correction, guardrails, and a two-step bilingual output formatter.

### 7.2 Agent Pipeline 

```
User query (Arabic or English)
        │
        ▼
Stage 0: Intent Routing  (intent_router.py)
    ↓ detect language, classify intent → Intent enum
    ↓ Intent values: TAX_QUERY, LAW_LOOKUP, LEGAL_ANALYSIS,
      INVESTMENT_QUERY, COMPLIANCE_CHECK, OPPORTUNITY_ASSESSMENT,
      INFRASTRUCTURE_PROJECT, FAQ, GENERAL_QUERY, OUT_OF_SCOPE

Stage 1: Plan Generation  (planner.py)
    ↓ maps intent + persona → ordered list of agent steps
    ↓ each step: { step_id, agent_name, tool_name, input_payload }

Stage 2: Plan Execution  (executor.py)
    ↓ for each step:
        ├── tool call (pg_law_lookup / rag_search / investment_catalog / mem0_query)
        └── agent dispatch → llm_client.structured_output()

Stage 3: Guardrails  (guardrails.py)
    ↓ validate_final_output() → builds typed envelope
    ↓ legal intents   → LegalAnswer schema
    ↓ investment intents → InvestmentAnswer schema
    ↓ enforce_legal_invariants() / enforce_investment_invariants()

Stage 4: Response
    ↓ OrchestratorResponse { intent, raw_output, safe_output, warnings }

```

### 7.3 Environment Configuration

| Variable | Default | Description |
|---|---|---|
| `LLM_BASE_URL` | `http://host.docker.internal:11434/v1` | OpenAI-compatible LLM endpoint |
| `LLM_MODEL` | `qwen2.5:7b` | Model name |
| `LLM_TIMEOUT_SECONDS` | `120` | LLM request timeout |
| `QDRANT_URL` | `http://qdrant:6333` | Qdrant endpoint |
| `RAG_ENABLE_RERANK` | `true` | Enable cross-encoder re-ranking |
| `RAG_ENABLE_REWRITE` | `true` | Enable LLM query rewrite |
| `RAG_SEARCH_LIMIT` | `20` | Vector search top-K before re-rank |
| `RAG_RERANK_LIMIT` | `5` | Final context chunks after re-rank |
| `MEM0_BASE_URL` | `http://host.docker.internal:7437` | Mem0 memory service |
| `THEMATIC_DATA_DIR` | `/app/data/thematic` | Pre-built thematic pack directory |

### 7.4 Prompt Architecture

The LLM receives a structured prompt composed of five sections:

```
[SYSTEM]
You are a Syrian Legal AI assistant. Answer only based on the provided legal context.
Cite sources as [N] inline. Distinguish between in-force and repealed provisions.
Always clarify if a law has been amended.

[MEMORY]
{user-specific facts from Mem0 — profession, jurisdiction, past questions}

[CONVERSATION HISTORY]
User: {turn N-2}
Assistant: {turn N-2 response}
User: {turn N-1}
Assistant: {turn N-1 response}

[LEGAL CONTEXT]
{format_context(results) — labelled, numbered blocks}

[QUERY]
{original user query}
```

---

## 8. Conversational Memory

The system implements a two-tier memory architecture:

### Tier 1: Short-Term Conversation Memory (PostgreSQL)

Every turn is persisted to PostgreSQL via the `conversation_history` table. The last `N` turns (configurable) are injected into the prompt on each request, providing within-session continuity. This handles:

- Pronoun resolution across turns ("what does Article 5 say?" → next turn "and the penalties in it?")
- Multi-turn legal reasoning ("given what you said about the investment law, does it apply to foreigners?")
- Session persistence across browser refreshes

### Tier 2: Long-Term User Memory (Mem0)

When `MEM0_BASE_URL` is configured, the orchestrator connects to a Mem0 instance running on the host. Mem0 extracts and stores persistent user-level facts:

```
User memory examples:
  - "User is a corporate lawyer specializing in investment law"
  - "User has previously asked about Law No. 18/2010 multiple times"
  - "User prefers answers in Arabic with English legal terms in parentheses"
  - "User's jurisdiction of interest: Damascus, Syria"
```

These facts are retrieved semantically at the start of each request and injected into the `[MEMORY]` section of the prompt, personalizing answers without requiring the user to re-state context.

### Memory Flow

```
Incoming query
    │
    ▼
Mem0.search(query, user_id)  →  relevant user facts (Tier 2)
    │
    ▼
PostgreSQL.get_history(session_id, last_N)  →  recent turns (Tier 1)
    │
    ▼
Prompt assembly  →  [MEMORY] + [CONVERSATION HISTORY] + [CONTEXT] + [QUERY]
    │
    ▼
LLM response
    │
    ▼
PostgreSQL.save_turn(session_id, query, response)  →  Tier 1 update
Mem0.add(response_summary, user_id)               →  Tier 2 update
```

---

## 9. API Surface

### Backend (port 8000) — `main.py`

Core CRUD and session management:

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

RAG and conversational endpoints:

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/query` | RAG query → JSON response |
| `POST` | `/query/stream` | RAG query → SSE streamed response |
| `GET` | `/history/{session_id}` | Conversation history |
| `DELETE` | `/history/{session_id}` | Clear session history |
| `GET` | `/collections/status` | Qdrant collection stats |
| `POST` | `/ingest/trigger` | Trigger incremental ingest (admin) |

---

## 10. Frontend Integration

The SvelteKit frontend (port 5173) communicates exclusively with the orchestrator (port 8010) for legal queries and the backend (port 8000) for session management and browsing.

**Streaming responses** are consumed via `EventSource` / Server-Sent Events:

```javascript
const es = new EventSource(`http://localhost:8010/query/stream?q=${encodeURIComponent(query)}`);
es.onmessage = (e) => appendToken(JSON.parse(e.data).token);
es.onerror   = () => es.close();
```

Source citations `[1]`, `[2]` in the streamed response are resolved client-side against the `sources` array returned in the final SSE event, linking each citation to the `document_id`, `article_number`, `title_en`, and `detail_url` of the Qdrant point.

---

## 11. Evaluation Framework

The `eval` service (Dockerfile.eval) runs Ragas-based automated evaluation:

```bash
docker compose run --rm --profile eval eval python eval/ragas_eval.py
```

**Metrics evaluated:**

| Metric | Description |
|---|---|
| `faithfulness` | Are all claims in the answer grounded in the retrieved context? |
| `answer_relevancy` | Does the answer directly address the question? |
| `context_precision` | Are the retrieved chunks relevant to the question? |
| `context_recall` | Did retrieval surface the needed information? |

Evaluation runs against a golden dataset of `(question, ground_truth_answer, relevant_document_ids)` triples. Results are written to `data/eval_results.json` and printed per-question for manual inspection.

---
## 12. Data-Quality Pipeline (2026)

In June 2026 the corpus was extended with 80 decrees and orders issued by the post-transition Syrian government, scraped from the parliament website and merged into `legislation_master.json` via `adapt_syrian_memory_2026.py`. Several data-quality issues required a dedicated remediation pipeline.

### 12.1 Issues Found

| Issue | Root Cause | Count |
|---|---|---|
| Hex `canonical_id` (`69e38f142b40d73edccb7ccb`) | MongoDB ObjectId from scraper, never converted | 80 |
| `domain = "tax"` on non-tax entries | Incorrect default in scrape adapter | ~1,322 mis-classified |
| Missing `files` field | Parliament entries have no PDF; field was absent | 80 |
| Missing `law_number` | Scraper didn't extract numbers from title (`رقم /11/`) | 68 |
| Missing `query_aliases` | Aliases not generated for 2026 batch | 80 |

### 12.2 Domain Re-Classification (`enrich_aliases.py`)

`scripts/enrich_aliases.py --write --re-ingest` performs two operations:

1. **Domain re-classification** — keyword matching across Arabic title + summary reassigns `domain`:

| Domain | Before | After |
|---|---|---|
| administrative | 271 | 1,180 |
| general | 180 | 589 |
| **tax** | **1,322** | **108** |
| constitutional | 102 | 103 |
| infrastructure | 58 | 101 |
| criminal | 33 | 62 |
| financial | 128 | 60 |
| commercial | 88 | 57 |
| labor | 126 | 56 |

2. **Alias enrichment** — generates `query_aliases` from: official title, ministry-stripped title, inner title (minus `قرار رقم /N/` prefix), and `{number}/{year}` short-form.

### 12.3 Files Field Fix (`fix_2026_files.py`)

```bash
python3 scripts/fix_2026_files.py --write
69e38f142b40d73edccb7ccb → SYR_ORDER_11_2026_تشكيل_مجلس_الأعمال_السوري_الألماني
69c41b02a022c159eb2fc475 → SYR_DECREE_13_2026_إقرار_الحقوق_الثقافية_واللغوية
python3 scripts/enrich_aliases.py --write
python3 scripts/fix_2026_files.py --write
python3 scripts/fix_2026_ids.py --write

# Verify
docker compose --profile ingest run --rm ingestion \
  python /app/ingestion/etl_pipeline.py \
  --manifest /app/data/legislation_master.json --validate

## 13. Future Work — Agentic Self-Correction Loop

The current architecture is a single-pass RAG pipeline: retrieve → synthesize → respond. The next evolution is a **multi-turn agentic loop** that iteratively verifies and corrects its own output before returning an answer.

### 13.1 Motivation

Single-pass RAG can fail in three ways:
1. **Retrieval gaps** — the right article exists but was ranked below top-K.
2. **Synthesis errors** — the LLM misquotes or misinterprets a retrieved article.
3. **Coverage gaps** — the answer addresses the query but misses a critical related provision (e.g. answering a contract question without surfacing the relevant penalty clause).

A self-correction loop catches all three before the answer reaches the user.

### 12.2 Proposed Loop Architecture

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
│       │         ┌─────────────────────────▼───────────┐ │
│       └─────────│  Critique:                          │ │
│    new queries  │  · Are all citations valid?         │ │
│                 │  · Any unsupported claims?          │ │
│                 │  · Missing related provisions?      │ │
│                 │  → PASS / REFINE(new_queries)       │ │
│                 └────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────┘
    │
    ▼
Final verified answer + confidence score

```

### 12.3 Implementation Plan

#### Step 1: Verifier LLM Call

After synthesis, a second LLM call with a structured verification prompt:

```python
VERIFY_PROMPT = """
You are a legal accuracy verifier. Given the ANSWER and the CONTEXT:

1. Check every factual claim — does it appear in the context?
2. List any unsupported claims.
3. Identify query aspects the answer did not address.
4. Suggest 1-3 additional search queries if provisions are missing.

Respond as JSON:
{
  "verdict": "PASS" | "REFINE",
  "unsupported_claims": [...],
  "missing_aspects": [...],
  "additional_queries": [...]
}

"""
```

#### Step 2: Conditional Re-retrieval

If `verdict == "REFINE"`:

```python
for q in critique["additional_queries"]:
    new_results = retrieve(q, top_k=5)
    context += format_context(new_results)
answer = llm_synthesize(query, context)  # re-synthesize with augmented context


# Re-synthesize with augmented context
answer = llm_synthesize(query, context)
```

#### Step 3: Loop Termination

The loop terminates on any of:
- `verdict == "PASS"`
- Maximum iterations reached (default: 3) — return best answer with a confidence caveat
- No new results found in re-retrieval (context is exhausted)

#### Step 4: Confidence Scoring

Each final answer carries a confidence score computed from:

```python
confidence = (
    0.4 * avg_retrieval_score         # mean cosine similarity of used chunks
  + 0.3 * (1 - unsupported_claim_ratio) # fraction of claims verified
  + 0.3 * coverage_ratio              # fraction of query aspects addressed
)
```

Low-confidence answers (`< 0.6`) include a visible disclaimer in the UI: *"This answer may be incomplete. Consider consulting a licensed legal professional."*

### 12.4 Citation Hallucination Guard

A dedicated post-processing step before response delivery:

```python
def verify_citations(answer: str, results: list[SearchResult]) -> str:
    """
    Extract all [N] citations from the answer.
    For each citation, verify the cited text appears in the corresponding result.
    Replace unverifiable citations with [UNVERIFIED].
    """
    cited_ids = extract_citation_numbers(answer)
    for n in cited_ids:
        if n > len(results):
            answer = answer.replace(f"[{n}]", "[UNVERIFIED]")
            continue
        result = results[n - 1]
        # Check that the claim in the sentence containing [N] is present in result.payload
        claim_sentence = extract_sentence_with_citation(answer, n)
        if not verify_claim_against_source(claim_sentence, result.payload):
            answer = answer.replace(f"[{n}]", f"[{n}:UNVERIFIED]")
    return answer
```

### 12.5 Automatic Query Decomposition

For complex multi-part legal questions, an upstream decomposer splits the query before entering the loop:

```
"What are the penalties for tax evasion and how do I register a company?"
    ↓ decompose
[
  "penalties for tax evasion Syria criminal law",
  "company registration procedures Syria investment law"
]
    ↓ run parallel retrieval for each sub-query
    ↓ synthesize unified answer with cross-references
```

This prevents the retrieval router from missing half the question when one sub-query dominates the embedding space.

### 12.6 Tool-Augmented Agent (Longer Term)

Beyond self-correction, the orchestrator can be extended with tool-calling capabilities:

| Tool | Description |
|---|---|
| `search_legal_corpus` | Current vector search (already implemented) |
| `get_article_by_id` | Direct Qdrant lookup by `document_id` + `article_number` |
| `get_amendment_chain` | Follow `amended_by` / `supersedes` links to reconstruct a law's history |
| `search_case_law` | Filter `sovereign_legal_nodes` to `document_type: case_law` only |
| `lookup_regulation` | Get implementing regulations for a given law |
| `translate_to_arabic` | Translate EN query/answer components (Ollama) |
| `check_law_status` | Return current `status` + amendment history for a `canonical_id` |

The agent decides which tools to call based on the query type and uses the results to build a richer, more precise answer than pure RAG can achieve.

---

*This document is auto-maintained alongside the codebase. Update it whenever a service, collection schema, routing rule, or pipeline stage changes.*
