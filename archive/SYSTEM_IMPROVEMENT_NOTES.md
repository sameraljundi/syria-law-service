# System Architecture Improvement Notes

Following the clean-up and restructuring of the multi-agent orchestrator, we have established a ranked roadmap for future system improvements. The focus is placed on reducing latency and failure modes without introducing unnecessary orchestration complexity.

---

## 1. Primary Priorities (High Value, Lower Risk)

### 1.1 Parallelize Independent Executor Steps
- **Observation:** Preexisting plans run all steps sequentially (e.g., calling `MemoryAgent` -> `LawGraphAgent` -> `LegalResearchAgent` -> `CitationGuardAgent` -> `OutputFormatterAgent` one after another).
- **Recommendation:** Implement parallel step execution in `executor.py` for steps that do not have data dependencies (e.g., retrieving long-term memory via `MemoryAgent` and querying Qdrant via `LawGraphAgent`/`retrieval_router` concurrently using `asyncio.gather()`).

### 1.2 LLM Gateway Health Checks & Fast Fallback
- **Observation:** The local LLM backend (Ollama/LM Studio) occasionally runs on constrained VRAM, causing long completions calls to hit timeouts or cause model-thrashing.
- **Recommendation:** Implement short (2–5s) check-health pings and fast fallback logic in the LLM gateway to immediately detect dead or overloaded endpoints, avoiding long (120s) cascading timeouts.

### 1.3 Expand Alias Generation with Bilingual Synonym Mapping
- **Observation:** Business/Investment queries often use colloquial terms (e.g., "real estate purchase") that map poorly to formal Syrian statutory terms (e.g., "حقوق عينية عقارية" / "ملكية أجنبية").
- **Recommendation:** Expand the alias-generation stage during ingestion (`enrich_aliases.py`) to build a bilingual dictionary of legal synonyms and colloquial equivalents, inserting these directly into Qdrant point payloads to leverage the existing vector-first retrieval layer.

### 1.4 Deterministic Cleanup before LLM Guardrail Correction
- **Observation:** When output fails guardrails, the supervisor invokes a full LLM correction loop, adding latency.
- **Recommendation:** Add lightweight, regex-based pre-parsers for obvious cleanup and citation normalization before running LLM-based correction loops. Avoid creating a complex formatting layer to prevent it from becoming a hidden secondary formatter.

---

## 2. Secondary/Long-Term Priorities (Requires Caution)

### 2.1 Hybrid Sparse-Dense Retrieval & Reranking
- **Observation:** Pure vector search (`rag_search`) occasionally misses specific statutory numbers.
- **Recommendation:** Evaluate a hybrid sparse-dense (BM25 + Qdrant) stack and cross-encoder reranking *only* after profiling and measuring actual recall failures. This avoids adding unnecessary infrastructure and tuning complexity prematurely.

---

## 3. Ranked Roadmap

| Priority | Item | Impact | Effort | Risk | Why it matters |
|---|---|---:|---:|---:|---|
| 1 | Parallelize independent executor steps | High | Medium | Medium | Cuts end-to-end latency by running independent steps concurrently. |
| 2 | LLM gateway health checks + fast fallback | High | Medium | Medium | Reduces timeout cascades and model-thrashing when backends are unstable. |
| 3 | Deterministic cleanup before guardrail correction | Medium-High | Low | Low | Prevents unnecessary LLM correction loops for simple formatting/citation mismatches. |
| 4 | Expand alias generation with bilingual synonym mapping | Medium-High | Medium | Low-Medium | Improves recall for colloquial legal/business terms without changing retrieval stack. |
| 5 | Hybrid sparse-dense retrieval prototype | Medium | High | Medium-High | Helps short statutory lookups, but adds infrastructure and tuning complexity. |
| 6 | Cross-encoder reranking after hybrid retrieval | Medium | Medium-High | Medium | Can improve precision, but only after retrieval quality gaps are measured. |

---

## 4. Recommended Phases

### Phase 1: Operational Latency & Resilience
- Parallelize independent executor steps.
- Add LLM gateway health checks and short timeout probes.
- Add rule-based cleanup (obvious citation normalization) before LLM correction loops.

### Phase 2: Ingest Enrichment & Recall Tuning
- Expand alias generation with bilingual synonyms and colloquial mappings during ingest.
- Measure the effect on recall for specific legal term lookups.
- Add targeted tests for Arabic/English alias resolution.

### Phase 3: Retrieval Stack Evaluation (If Justified)
- Profile actual retrieval failure modes under the current vector-first baseline.
- Build a hybrid sparse-dense retrieval prototype *only* if baseline recall gaps warrant it.
- Compare prototype precision and latency against the baseline.
