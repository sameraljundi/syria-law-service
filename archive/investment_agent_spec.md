# Investment Agent — Design & Implementation Specification

> **Project:** Syrian Legal AI  
> **Component:** `investment_agent` — Specialized Investment Domain Orchestrator  
> **Status:** Specification v1.0 · June 2026  
> **Replaces:** `law18_specialist` (retired), `decree_tracker` (merged into this agent)

---

## 1. Purpose & Scope

The `investment_agent` is a dedicated orchestrator that handles **all queries touching the Syrian investment legal ecosystem** — statutes, amending decrees, governance bodies, arbitration, and regulatory instruments — grounded exclusively in official Syrian sources.

It is not a general legal assistant. It is the single authoritative entry point for anything investment-related: a user asking about Law 18, a 2026 ministerial decree amending it, the Syrian Investment Authority's mandate, or the rules of the Syrian International Arbitration Centre all route here.

### In Scope

| Category | Examples |
|---|---|
| **Investment statutes** | Legislative Decree 18/1971, Investment Law amendments |
| **Amending decrees** | Any 2025/2026 decree modifying an investment-domain law |
| **Governance bodies** | Syrian Investment Authority (SIA), Supreme Investment Council |
| **Arbitration** | Syrian International Arbitration Centre (SIAC), dispute resolution |
| **Sector regulations** | Banking, energy, telecoms, real estate investment rules |
| **Tax incentives** | Investment tax exemptions, customs waivers |
| **Company formation law** | Incorporation under investment frameworks |
| **International agreements** | BITs (Bilateral Investment Treaties), trade agreements |

### Out of Scope

General criminal law, family law, labor law (unless intersecting investment), and procedural guides (those remain in `sector_advisory`).

---

## 2. Official Source Hierarchy

The agent enforces a strict **source hierarchy**. Only official Syrian sources are considered authoritative. The hierarchy determines citation precedence when sources conflict:

```
Tier 1 — PRIMARY LAW (highest authority)
  ├── Syrian Constitution (2012)
  ├── Legislative Decrees (مراسيم تشريعية)
  └── Laws enacted by People's Assembly (قوانين)

Tier 2 — IMPLEMENTING REGULATION
  ├── Prime Ministerial Decrees (مراسيم رئاسة مجلس الوزراء)
  ├── Council of Ministers Decisions (قرارات مجلس الوزراء)
  └── Ministerial Orders (قرارات وزارية)

Tier 3 — REGULATORY GUIDANCE
  ├── Syrian Investment Authority circulars
  ├── Central Bank of Syria directives
  └── Sectoral regulatory body instructions

Tier 4 — TREATY & INTERNATIONAL (supplementary)
  ├── Bilateral Investment Treaties
  └── ICSID/arbitration conventions ratified by Syria
```

The LLM prompt explicitly instructs the model to cite the highest-tier source available and flag when only Tier 3/4 sources cover a question.

---

## 3. Architecture Position

```
Incoming query
      │
      ▼
┌──────────────────────────────────────────────────┐
│                   SUPERVISOR                     │
│              (intent_router.py)                  │
│                                                  │
│  investment_triggers detected  ──────────────────┼──► investment_agent
│  General legal queries         ──────────────────┼──► legal_research
│  Procedural/how-to guides      ──────────────────┼──► sector_advisory
│  Company formation steps       ──────────────────┼──► formation_advisor
└──────────────────────────────────────────────────┘
                      │
                      ▼ (investment_agent path)
┌─────────────────────────────────────────────────────────────────────┐
│                     INVESTMENT AGENT                                │
│                                                                     │
│  Stage 0 · Query Classification                                     │
│     intent: statute_lookup | amendment_check | governance_query |   │
│             arbitration_query | sector_regulation | treaty_query    │
│                                                                     │
│  Stage 1 · Entity Extraction                                        │
│     law numbers, article numbers, body names, dates, sectors        │
│                                                                     │
│  Stage 2 · Parallel Multi-Vector Retrieval                          │
│     ├── [A] Primary statute/decree retrieval (document-scoped)      │
│     ├── [B] Amendment retrieval (year ≥ 2020, linked by payload)    │
│     ├── [C] Governance body retrieval (SIA, SIC mandates)           │
│     └── [D] Arbitration/treaty retrieval (if intent matches)        │
│     All four run in parallel via asyncio.gather()                   │
│                                                                     │
│  Stage 3 · Amendment Chain Resolution                               │
│     follow amended_by / superseded_by chains                        │
│     mark article status: in_force / amended / repealed              │
│     build chronological amendment timeline                          │
│                                                                     │
│  Stage 4 · Source Tier Ranking                                      │
│     rank retrieved chunks by official source hierarchy (Tier 1–4)   │
│     promote Tier 1 results, flag if answer relies on Tier 3/4 only  │
│                                                                     │
│  Stage 5 · LLM Synthesis                                            │
│     structured prompt: tiered context + amendment timeline          │
│     instruction: state effective date, flag amendments, cite tier   │
│                                                                     │
│  Stage 6 · Response Assembly                                        │
│     answer + amendment_timeline + source_tiers + confidence         │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 4. Investment Domain Registry

The registry is the agent's knowledge of the investment legal ecosystem. It is config-driven — no code changes needed to add new statutes or bodies.

```python
# backend/app/agents/investment_agent/registry.py

INVESTMENT_REGISTRY = {

    # ── CORE INVESTMENT STATUTES ─────────────────────────────────────────
    "statutes": {
        "SYR_DECREE_18_1971": {
            "label_ar": "المرسوم التشريعي رقم 18 لعام 1971 (الاستثمار)",
            "label_en": "Legislative Decree No. 18/1971 (Investment)",
            "triggers_ar": ["قانون 18", "المرسوم 18", "قانون الاستثمار رقم 18",
                             "مرسوم تشريعي 18", "قانون الاستثمار"],
            "triggers_en": ["law 18", "decree 18", "investment law 18",
                             "legislative decree 18"],
            "source_tier": 1,
            "monitor_from_year": 2020,
            "domains": ["investment"],
        },
        # Add future investment statutes here
        # "SYR_LAW_INVESTMENT_2021": { ... }
    },

    # ── GOVERNANCE BODIES ────────────────────────────────────────────────
    "governance": {
        "SYRIAN_INVESTMENT_AUTHORITY": {
            "label_ar": "هيئة الاستثمار السورية",
            "label_en": "Syrian Investment Authority (SIA)",
            "triggers_ar": ["هيئة الاستثمار", "هيئة الاستثمار السورية", "SIA"],
            "triggers_en": ["investment authority", "SIA", "syrian investment authority"],
            "source_tier": 3,
            "document_ids": [],          # populate with SIA circular IDs after ingestion
        },
        "SUPREME_INVESTMENT_COUNCIL": {
            "label_ar": "المجلس الأعلى للاستثمار",
            "label_en": "Supreme Investment Council",
            "triggers_ar": ["المجلس الأعلى للاستثمار", "مجلس الاستثمار الأعلى"],
            "triggers_en": ["supreme investment council", "investment council"],
            "source_tier": 2,
            "document_ids": [],
        },
    },

    # ── ARBITRATION ──────────────────────────────────────────────────────
    "arbitration": {
        "SIAC": {
            "label_ar": "مركز التحكيم التجاري الدولي السوري",
            "label_en": "Syrian International Arbitration Centre (SIAC)",
            "triggers_ar": ["مركز التحكيم", "التحكيم السوري", "التحكيم الدولي السوري",
                             "SIAC", "فض النزاعات الاستثمارية"],
            "triggers_en": ["arbitration centre", "SIAC", "investment arbitration",
                             "dispute resolution", "syrian arbitration"],
            "source_tier": 2,
            "document_ids": [],
        },
    },

    # ── BROAD INVESTMENT INTENT TRIGGERS (no specific entity) ────────────
    "general_triggers_ar": [
        "استثمار", "مستثمر", "استثمارات", "ترخيص استثماري",
        "إعفاء ضريبي", "ضمانات الاستثمار", "حوافز الاستثمار",
        "نزاع استثماري", "عقد استثماري", "مناخ الاستثمار",
    ],
    "general_triggers_en": [
        "invest", "investor", "investment", "investment license",
        "tax exemption", "investment guarantee", "investment incentive",
        "investment dispute", "investment contract", "investment climate",
    ],
}
```

---

## 5. Query Classification (Stage 0)

```python
# backend/app/agents/investment_agent/classifier.py

from enum import Enum

class InvestmentIntent(str, Enum):
    STATUTE_LOOKUP    = "statute_lookup"       # "what does article 5 of law 18 say?"
    AMENDMENT_CHECK   = "amendment_check"      # "has law 18 been amended recently?"
    GOVERNANCE_QUERY  = "governance_query"     # "what is the SIA's role?"
    ARBITRATION_QUERY = "arbitration_query"    # "how does investment arbitration work in Syria?"
    SECTOR_REGULATION = "sector_regulation"    # "what are the investment rules for banking?"
    TREATY_QUERY      = "treaty_query"         # "does Syria have a BIT with Germany?"
    GENERAL           = "general"              # broad investment question

INTENT_SIGNALS = {
    InvestmentIntent.AMENDMENT_CHECK:   ["تعديل", "تغيير", "مرسوم جديد", "آخر تعديل",
                                          "amended", "changed", "latest decree", "recent change"],
    InvestmentIntent.ARBITRATION_QUERY: ["تحكيم", "نزاع", "مركز التحكيم", "SIAC",
                                          "arbitration", "dispute", "ICSID"],
    InvestmentIntent.GOVERNANCE_QUERY:  ["هيئة الاستثمار", "مجلس الاستثمار", "SIA",
                                          "investment authority", "investment council"],
    InvestmentIntent.TREATY_QUERY:      ["اتفاقية", "معاهدة", "BIT", "دولي",
                                          "treaty", "agreement", "bilateral", "BIT"],
    InvestmentIntent.STATUTE_LOOKUP:    ["المادة", "نص", "article", "section", "provision"],
}

def classify_intent(query: str) -> InvestmentIntent:
    q = query.lower()
    for intent, signals in INTENT_SIGNALS.items():
        if any(s in q for s in signals):
            return intent
    return InvestmentIntent.GENERAL
```

---

## 6. Full Agent Implementation

```python
# backend/app/agents/investment_agent/agent.py

import asyncio
import logging
from typing import Optional

from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny, Range

from app.agents.investment_agent.registry import INVESTMENT_REGISTRY
from app.agents.investment_agent.classifier import InvestmentIntent, classify_intent
from ingestion.retrieval_router import RetrievalRouter

logger = logging.getLogger("INVESTMENT_AGENT")
COLLECTION = "sovereign_legal_nodes"


class InvestmentAgent:

    def __init__(self, qdrant: QdrantClient, router: RetrievalRouter, llm_client):
        self.qdrant  = qdrant
        self.router  = router
        self.llm     = llm_client

    # ──────────────────────────────────────────────────────────────────
    # Public entry point
    # ──────────────────────────────────────────────────────────────────

    async def run(self, query: str, conversation_history: list) -> dict:
        logger.info(f"[INVESTMENT AGENT] Query: {query}")

        intent         = classify_intent(query)
        article_number = self._extract_article_number(query)
        statute_id     = self._detect_statute(query)

        logger.info(f"[INVESTMENT AGENT] Intent: {intent} | Statute: {statute_id} | Article: {article_number}")

        # Stage 2: parallel multi-vector retrieval
        statute_task    = self._retrieve_statute(statute_id, article_number)
        amendment_task  = self._retrieve_amendments(statute_id)
        governance_task = self._retrieve_governance(query, intent)
        arbitration_task = self._retrieve_arbitration(query, intent)

        statute_results, amendment_results, governance_results, arbitration_results = \
            await asyncio.gather(statute_task, amendment_task, governance_task, arbitration_task)

        # Stage 3: amendment chain
        timeline = self._build_amendment_timeline(statute_results, amendment_results, article_number)

        # Stage 4: tier ranking
        all_results = self._rank_by_tier(statute_results, amendment_results, governance_results, arbitration_results)

        # Stage 5: synthesis
        context = self._format_context(all_results, timeline, intent)
        answer  = await self._synthesize(query, context, conversation_history, intent)

        return {
            "answer":               answer,
            "intent":               intent,
            "statute":              statute_id,
            "article_number":       article_number,
            "has_recent_amendments": len(amendment_results) > 0,
            "amendment_timeline":   timeline,
            "sources":              all_results,
            "agent":                "investment_agent",
        }

    # ──────────────────────────────────────────────────────────────────
    # Entity extraction
    # ──────────────────────────────────────────────────────────────────

    def _detect_statute(self, query: str) -> Optional[str]:
        q = query.lower()
        for cid, meta in INVESTMENT_REGISTRY["statutes"].items():
            if any(t in q for t in meta["triggers_ar"] + meta["triggers_en"]):
                return cid
        return None  # general investment query, no specific statute

    def _extract_article_number(self, query: str) -> Optional[str]:
        import re
        AR_ORDINALS = {
            "الأولى":"1","الأول":"1","الثانية":"2","الثاني":"2",
            "الثالثة":"3","الثالث":"3","الرابعة":"4","الرابع":"4",
            "الخامسة":"5","الخامس":"5","السادسة":"6","السادس":"6",
            "السابعة":"7","السابع":"7","الثامنة":"8","الثامن":"8",
            "التاسعة":"9","التاسع":"9","العاشرة":"10","العاشر":"10",
        }
        for ar, digit in AR_ORDINALS.items():
            if ar in query:
                return digit
        m = re.search(r"(?:المادة|article|art\.?)\s*(\d+)", query, re.IGNORECASE)
        return m.group(1) if m else None

    # ──────────────────────────────────────────────────────────────────
    # Retrieval stages (all async, run in parallel)
    # ──────────────────────────────────────────────────────────────────

    async def _retrieve_statute(self, statute_id: Optional[str], article_number: Optional[str]) -> list:
        if not statute_id:
            # Semantic search across entire investment domain
            return await self.router.retrieve(
                query="investment law Syria",
                legal_filter={"domain": "investment", "status": "in_force"},
                top_k=8,
            )

        must = [
            FieldCondition(key="document_id", match=MatchValue(value=statute_id)),
            FieldCondition(key="status",      match=MatchValue(value="in_force")),
        ]
        if article_number:
            must.append(FieldCondition(key="article_number", match=MatchValue(value=article_number)))
            limit = 3
        else:
            limit = 8

        return self.qdrant.scroll(
            collection_name=COLLECTION,
            scroll_filter=Filter(must=must),
            limit=limit,
            with_payload=True,
        )[0]

    async def _retrieve_amendments(self, statute_id: Optional[str]) -> list:
        if not statute_id:
            # Retrieve any recent investment-domain decree
            return self.qdrant.scroll(
                collection_name=COLLECTION,
                scroll_filter=Filter(must=[
                    FieldCondition(key="domain", match=MatchValue(value="investment")),
                    FieldCondition(key="year",   range=Range(gte=2020)),
                    FieldCondition(key="document_type", match=MatchAny(any=["decree","regulation","circular"])),
                ]),
                limit=10,
                with_payload=True,
            )[0]

        results = self.qdrant.scroll(
            collection_name=COLLECTION,
            scroll_filter=Filter(
                must=[FieldCondition(key="year", range=Range(gte=2020))],
                should=[
                    FieldCondition(key="amended_by",            match=MatchAny(any=[statute_id])),
                    FieldCondition(key="supersedes",            match=MatchValue(value=statute_id)),
                    FieldCondition(key="related_canonical_ids", match=MatchAny(any=[statute_id])),
                ],
                minimum_should=1,
            ),
            limit=20,
            with_payload=True,
        )[0]

        results.sort(key=lambda r: (r.payload.get("year", 0), r.payload.get("effective_date", "")))
        return results

    async def _retrieve_governance(self, query: str, intent: InvestmentIntent) -> list:
        if intent not in (InvestmentIntent.GOVERNANCE_QUERY, InvestmentIntent.GENERAL):
            return []

        return self.qdrant.scroll(
            collection_name=COLLECTION,
            scroll_filter=Filter(must=[
                FieldCondition(key="domain",        match=MatchValue(value="investment")),
                FieldCondition(key="document_type", match=MatchAny(
                    any=["regulation", "circular", "decree"]
                )),
                FieldCondition(key="issuing_authority", match=MatchAny(any=[
                    "Syrian Investment Authority",
                    "هيئة الاستثمار السورية",
                    "Supreme Investment Council",
                    "المجلس الأعلى للاستثمار",
                    "Council of Ministers",
                    "مجلس الوزراء",
                ])),
            ]),
            limit=5,
            with_payload=True,
        )[0]

    async def _retrieve_arbitration(self, query: str, intent: InvestmentIntent) -> list:
        if intent != InvestmentIntent.ARBITRATION_QUERY:
            return []

        return self.qdrant.scroll(
            collection_name=COLLECTION,
            scroll_filter=Filter(must=[
                FieldCondition(key="domain", match=MatchAny(any=["investment", "commercial"])),
                FieldCondition(key="topics", match=MatchAny(any=[
                    "arbitration", "تحكيم", "dispute resolution", "فض النزاعات",
                    "SIAC", "ICSID",
                ])),
            ]),
            limit=5,
            with_payload=True,
        )[0]

    # ──────────────────────────────────────────────────────────────────
    # Amendment timeline
    # ──────────────────────────────────────────────────────────────────

    def _build_amendment_timeline(self, primary: list, amendments: list, article_number: Optional[str]) -> list:
        timeline = []
        for r in primary:
            if r.payload.get("article_number") in (article_number, "overview", None):
                timeline.append({
                    "event": "ENACTED",
                    "date":  r.payload.get("effective_date", "Unknown"),
                    "document_id": r.payload.get("document_id"),
                    "title": r.payload.get("title_ar") or r.payload.get("title_en"),
                    "status": r.payload.get("status"),
                    "source_tier": 1,
                })
                break

        for r in amendments:
            p = r.payload
            timeline.append({
                "event":             "AMENDED" if p.get("status") != "repealed" else "REPEALED",
                "date":              p.get("effective_date") or str(p.get("year", "?")),
                "document_id":       p.get("document_id"),
                "title":             p.get("title_ar") or p.get("title_en"),
                "issuing_authority": p.get("issuing_authority"),
                "amendment_note":    p.get("amendment_note"),
                "source_tier":       self._infer_tier(p),
            })

        return sorted(timeline, key=lambda e: e.get("date", ""))

    def _infer_tier(self, payload: dict) -> int:
        authority = (payload.get("issuing_authority") or "").lower()
        doc_type  = (payload.get("document_type")     or "").lower()
        if "people" in authority or "assembly" in authority or doc_type == "legislation":
            return 1
        if "council of ministers" in authority or "prime minister" in authority or doc_type == "decree":
            return 2
        if "ministry" in authority or "وزار" in authority or doc_type == "regulation":
            return 2
        return 3

    # ──────────────────────────────────────────────────────────────────
    # Tier ranking
    # ──────────────────────────────────────────────────────────────────

    def _rank_by_tier(self, *result_lists) -> list:
        all_results = [r for lst in result_lists for r in lst]
        return sorted(all_results, key=lambda r: self._infer_tier(r.payload))

    # ──────────────────────────────────────────────────────────────────
    # Context formatting
    # ──────────────────────────────────────────────────────────────────

    def _format_context(self, results: list, timeline: list, intent: InvestmentIntent) -> str:
        blocks = []
        tier_labels = {1: "PRIMARY LAW", 2: "IMPLEMENTING REGULATION", 3: "REGULATORY GUIDANCE", 4: "TREATY"}

        for i, r in enumerate(results, 1):
            p    = r.payload
            tier = self._infer_tier(p)
            blocks.append(
                f"[{i}] [TIER {tier} — {tier_labels.get(tier,'?')}]\n"
                f"{p.get('title_ar','')} | {p.get('title_en','')}\n"
                f"Article: {p.get('article_number','')} | Status: {p.get('status','')} | Year: {p.get('year','')}\n"
                f"Issued by: {p.get('issuing_authority','')}\n"
                f"Arabic: {p.get('text_arabic','')}\n"
                f"English: {p.get('text_english','')}"
            )

        if timeline:
            blocks.append("\n=== AMENDMENT TIMELINE ===")
            for e in timeline:
                blocks.append(
                    f"• {e['date']} | {e['event']} | [Tier {e.get('source_tier','?')}] {e.get('title','')}"
                    + (f"\n  Note: {e['amendment_note']}" if e.get("amendment_note") else "")
                )

        return "\n\n".join(blocks)

    # ──────────────────────────────────────────────────────────────────
    # LLM synthesis
    # ──────────────────────────────────────────────────────────────────

    async def _synthesize(self, query: str, context: str, history: list, intent: InvestmentIntent) -> str:
        system_prompt = """أنت مساعد قانوني استثماري متخصص في التشريعات والمراسيم السورية المتعلقة بالاستثمار.

مصادرك الحصرية: المراسيم التشريعية، القوانين، قرارات مجلس الوزراء، والتعاميم الرسمية لهيئة الاستثمار السورية.

قواعد الإجابة:
1. استند حصراً إلى السياق القانوني المقدَّم. لا تخمِّن ولا تستكمل من ذاكرتك.
2. رتِّب المصادر حسب الأولوية: القانون (Tier 1) > المرسوم التنفيذي (Tier 2) > التعميم (Tier 3).
3. إذا كانت مادة معدَّلة: اذكر النص الأصلي أولاً، ثم التعديل مع تاريخه والجهة المُصدِرة.
4. إذا كانت مادة ملغاة: نبِّه المستخدم في بداية الإجابة بوضوح.
5. إذا كان السياق يعتمد على Tier 3 فقط (تعاميم/إرشادات): أوضح ذلك وأشر إلى غياب النص القانوني الأساسي.
6. أرفق جدولاً زمنياً للتعديلات في نهاية كل إجابة تخص نصاً قانونياً محدداً.
7. استشهد بالمصادر بالصيغة [N].

You are a Syrian investment law specialist. Answer in the same language as the user's query.
Always surface: (a) current in-force status, (b) any amendments since 2020, (c) the issuing authority tier."""

        messages = [{"role": "system", "content": system_prompt}]
        for turn in history[-4:]:
            messages.append({"role": "user",      "content": turn["query"]})
            messages.append({"role": "assistant", "content": turn["answer"]})
        messages.append({
            "role": "user",
            "content": f"[LEGAL CONTEXT — INVESTMENT DOMAIN]\n{context}\n\n[QUERY]\n{query}"
        })

        response = await self.llm.chat.completions.create(
            model="qwen2.5:7b",
            messages=messages,
            stream=False,
        )
        return response.choices[0].message.content
```

---

## 7. Supervisor Integration

```python
# backend/app/main_orchestrator.py  (patch)

from app.agents.investment_agent.registry import INVESTMENT_REGISTRY
from app.agents.investment_agent.agent    import InvestmentAgent

investment_agent = InvestmentAgent(qdrant_client, retrieval_router, llm_client)

def _is_investment_query(query: str) -> bool:
    q = query.lower()
    # Specific statute triggers
    for meta in INVESTMENT_REGISTRY["statutes"].values():
        if any(t in q for t in meta["triggers_ar"] + meta["triggers_en"]):
            return True
    # Governance body triggers
    for meta in INVESTMENT_REGISTRY["governance"].values():
        if any(t in q for t in meta["triggers_ar"] + meta["triggers_en"]):
            return True
    # Arbitration triggers
    for meta in INVESTMENT_REGISTRY["arbitration"].values():
        if any(t in q for t in meta["triggers_ar"] + meta["triggers_en"]):
            return True
    # General investment intent
    if any(t in q for t in INVESTMENT_REGISTRY["general_triggers_ar"] + INVESTMENT_REGISTRY["general_triggers_en"]):
        return True
    return False

@app.post("/api/query")
async def query_endpoint(request: QueryRequest):
    query   = request.query
    history = await get_conversation_history(request.session_id, last_n=4)

    # Investment agent check — before general supervisor routing
    if _is_investment_query(query):
        logger.info("[SUPERVISOR] Routed to: investment_agent")
        result = await investment_agent.run(query, history)
        await save_turn(request.session_id, query, result["answer"])
        return result

    # Existing supervisor routing (unchanged)
    route = supervisor.route(query)
    ...
```

---

## 8. Routing Decision Table

| Query | Detected Signal | Routed To |
|---|---|---|
| ما نص المادة 5 من قانون 18؟ | `قانون 18` + `المادة` | `investment_agent` → STATUTE_LOOKUP |
| هل عُدِّل قانون الاستثمار مؤخراً؟ | `قانون الاستثمار` + `تعديل` | `investment_agent` → AMENDMENT_CHECK |
| ما صلاحيات هيئة الاستثمار السورية؟ | `هيئة الاستثمار` | `investment_agent` → GOVERNANCE_QUERY |
| كيف يعمل التحكيم الاستثماري في سوريا؟ | `التحكيم الاستثماري` | `investment_agent` → ARBITRATION_QUERY |
| كيف أسجِّل شركة في سوريا؟ | `تسجيل شركة` (procedural) | `sector_advisory` / `formation_advisor` |
| ما عقوبة التهرب الضريبي؟ | No investment trigger | `legal_research` |

---

## 9. Frontend Response Rendering

The `investment_agent` returns a richer response object. The frontend renders additional UI elements:

```javascript
// Extra UI elements for investment_agent responses:

// 1. Amendment warning badge (top of message)
if (response.has_recent_amendments) {
  showBadge("⚠️ هذا النص شهد تعديلات حديثة");
}

// 2. Source tier indicator (per citation)
// [1] renders as [1 · Tier 1 — Primary Law]

// 3. Collapsible amendment timeline (bottom of message)
renderAmendmentTimeline(response.amendment_timeline);

// 4. Agent label in message footer
showAgentLabel("Investment Agent · Official Sources Only");
```

---

## 10. Qdrant Payload Requirements

For full amendment tracking, all investment-domain decrees in `sovereign_legal_nodes` need these fields populated:

| Field | Purpose | Priority |
|---|---|---|
| `domain = "investment"` | Enables domain-scoped retrieval | **Critical** |
| `amended_by: [canonical_id]` | Links amending decree to original statute | **Critical** |
| `related_canonical_ids` | Broader linkage for related laws | High |
| `year` (integer) | Enables `year ≥ 2020` range filter | **Critical** |
| `effective_date` | ISO 8601 date for timeline ordering | High |
| `amendment_note` | Human-readable change description | Medium |
| `issuing_authority` | Determines source tier | High |
| `document_type` | `decree`, `regulation`, `circular`, etc. | High |

### Pre-Deployment Audit

```bash
docker compose exec backend python3 - << 'EOF'
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, Range

q = QdrantClient("http://qdrant:6333")

# Investment domain coverage
hits, _ = q.scroll(
    collection_name="sovereign_legal_nodes",
    scroll_filter=Filter(must=[
        FieldCondition(key="domain", match=MatchValue(value="investment")),
    ]),
    limit=500, with_payload=True,
)
print(f"Investment domain docs: {len(hits)}")

# Recent amendment coverage (2020+)
recent, _ = q.scroll(
    collection_name="sovereign_legal_nodes",
    scroll_filter=Filter(must=[
        FieldCondition(key="domain", match=MatchValue(value="investment")),
        FieldCondition(key="year",   range=Range(gte=2020)),
    ]),
    limit=100, with_payload=True,
)
print(f"Investment docs since 2020: {len(recent)}")
for h in recent:
    print(f"  {h.payload.get('document_id')} | {h.payload.get('year')} | amended_by={h.payload.get('amended_by','—')}")
EOF
```

---

## 11. Implementation Checklist

- [ ] Create `backend/app/agents/investment_agent/` directory
- [ ] Add `__init__.py`, `registry.py`, `classifier.py`, `agent.py`
- [ ] Patch `main_orchestrator.py` — add `_is_investment_query()` check before supervisor routing
- [ ] Remove `law18_specialist` routing rule from supervisor
- [ ] Run Qdrant payload audit (Section 10)
- [ ] For any investment-domain 2020+ decree missing `amended_by`: update manifest and re-ingest
- [ ] Add `AmendmentTimeline` Svelte component + amendment badge to frontend
- [ ] Add agent label footer to chat message renderer
- [ ] Update `ARCHITECTURE.md` Section 7 to document `investment_agent`
- [ ] Add investment-domain eval cases to golden dataset (statute lookup, amendment check, governance, arbitration)
- [ ] Test queries:
  - `ما نص المادة الخامسة من قانون الاستثمار رقم 18؟`
  - `هل عُدِّل قانون الاستثمار مؤخراً؟`
  - `ما صلاحيات هيئة الاستثمار السورية؟`
  - `كيف يعمل التحكيم الاستثماري في سوريا؟`
  - `what are the investment guarantees under Syrian law?`

---

*This agent supersedes `law18_specialist` and the draft `decree_tracker`. Update this spec whenever the registry, intent classifier, or retrieval strategy changes.*
