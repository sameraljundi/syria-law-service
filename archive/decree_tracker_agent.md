# Decree Tracker Agent — Design & Implementation Specification

> **Project:** Syrian Legal AI  
> **Component:** `decree_tracker` — Orchestrated Amendment-Monitoring Agent  
> **Status:** Specification v1.0 · June 2026  
> **Scope:** Law 18 (Legislative Decree 18/1971) + all future high-priority statutes

---

## 1. Purpose & Motivation

The `legal_research` agent retrieves the best matching chunks for a given query but operates in a **single-pass, query-reactive** mode — it answers what the user asks, not what the user *should also know*. For Law 18 and any foundational investment statute, this is insufficient: a 2026 ministerial order can silently repeal or restrict a provision the user is relying on, and the single-pass agent will not surface it unless the user happens to ask.

The `decree_tracker` is an **orchestrated, proactive agent** whose sole purpose is to:

1. Detect when a query touches a monitored statute (Law 18 or any watchlist entry).
2. Retrieve the current in-force version of the relevant article(s).
3. Independently retrieve all amending decrees from 2025 onward that affect those articles.
4. Synthesize a unified, temporally-correct answer that surfaces the original provision **and** any override.
5. Attach an amendment timeline to the response so the user always knows the legal state as of today.

---

## 2. Architecture Position

```
Incoming query
      │
      ▼
┌─────────────────────────────────────────────┐
│              SUPERVISOR                     │
│  (intent_router.py)                         │
│                                             │
│  LAW18_TRIGGERS / WATCHLIST_TRIGGERS  ──────┼──► decree_tracker agent
│  Legal general queries               ──────┼──► legal_research agent
│  Business/procedural                ──────┼──► sector_advisory agent
│  Company formation                  ──────┼──► formation_advisor agent
└─────────────────────────────────────────────┘
                    │
                    ▼ (decree_tracker path)
┌─────────────────────────────────────────────────────────────────┐
│                   DECREE TRACKER AGENT                          │
│                                                                 │
│  Stage 1: Article Identification                                │
│     ↓ extract article number(s) from query                      │
│     ↓ map to document_id(s) from STATUTE_WATCHLIST              │
│                                                                 │
│  Stage 2: Parallel Dual Retrieval                               │
│     ↓ [A] Primary statute retrieval (document-scoped)           │
│     ↓ [B] Amendment retrieval (year ≥ 2025, amendment fields)   │
│     ↓ Both run in parallel via asyncio.gather()                 │
│                                                                 │
│  Stage 3: Amendment Chain Resolution                            │
│     ↓ follow amended_by / superseded_by links                   │
│     ↓ sort amendments chronologically                           │
│     ↓ mark article status: in_force / amended / repealed        │
│                                                                 │
│  Stage 4: LLM Synthesis                                         │
│     ↓ structured prompt: original article + amendments          │
│     ↓ instruction: always state effective date of latest change │
│                                                                 │
│  Stage 5: Amendment Timeline Attachment                         │
│     ↓ append structured timeline block to response              │
│     ↓ surface warning badge if article status ≠ in_force        │
└─────────────────────────────────────────────────────────────────┘
```

The `decree_tracker` is **not a replacement** for `legal_research` — it is a specialist layer invoked only when a watchlist statute is detected. The `legal_research` agent remains the default for general queries.

---

## 3. Statute Watchlist

The watchlist is a config-driven list of monitored statutes. Any statute on the watchlist receives the full amendment-tracking treatment. New statutes are added without code changes — only a YAML/JSON config update is required.

```python
# backend/app/agents/decree_tracker/watchlist.py

STATUTE_WATCHLIST = {
    "SYR_DECREE_18_1971": {
        "label": "Investment Law No. 18/1971",
        "triggers_ar": ["قانون 18", "المرسوم 18", "قانون الاستثمار رقم 18",
                         "مرسوم تشريعي 18", "قانون الاستثمار"],
        "triggers_en": ["law 18", "decree 18", "investment law 18",
                         "legislative decree 18"],
        "priority": "HIGH",
        "monitor_from_year": 2020,    # surface amendments from this year onward
        "always_check_status": True,  # always verify article status before answering
    },
    # Add future statutes here — no code changes needed
    # "SYR_LAW_25_2003": {
    #     "label": "Tax Evasion Law No. 25/2003",
    #     "triggers_ar": ["قانون 25", "قانون التهرب الضريبي"],
    #     ...
    # },
}

def detect_watchlist_statute(query: str) -> str | None:
    """Return the canonical_id of the first watchlist statute matched, or None."""
    q = query.lower()
    for canonical_id, meta in STATUTE_WATCHLIST.items():
        if any(t in q for t in meta["triggers_ar"] + meta["triggers_en"]):
            return canonical_id
    return None
```

---

## 4. Full Implementation

### 4.1 Agent File

```python
# backend/app/agents/decree_tracker/agent.py

import asyncio
import logging
from datetime import datetime
from typing import Optional

from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny, Range

from app.agents.decree_tracker.watchlist import STATUTE_WATCHLIST, detect_watchlist_statute
from ingestion.retrieval_router import RetrievalRouter

logger = logging.getLogger("DECREE_TRACKER")

COLLECTION = "sovereign_legal_nodes"
CURRENT_YEAR = datetime.now().year


class DecreeTrackerAgent:
    """
    Orchestrated agent that retrieves the in-force version of a monitored
    statute's article(s) AND all amendments from 2025 onward, then synthesizes
    a temporally-correct answer with an amendment timeline.
    """

    def __init__(self, qdrant: QdrantClient, router: RetrievalRouter, llm_client):
        self.qdrant = qdrant
        self.router = router
        self.llm = llm_client

    # ------------------------------------------------------------------ #
    # Public entry point                                                   #
    # ------------------------------------------------------------------ #

    async def run(self, query: str, canonical_id: str, conversation_history: list) -> dict:
        logger.info(f"[DECREE TRACKER] Query: {query}")
        logger.info(f"[DECREE TRACKER] Statute: {canonical_id}")

        meta = STATUTE_WATCHLIST[canonical_id]
        article_number = self._extract_article_number(query)

        # Stage 2: parallel dual retrieval
        primary_results, amendment_results = await asyncio.gather(
            self._retrieve_primary(canonical_id, article_number),
            self._retrieve_amendments(canonical_id, meta["monitor_from_year"]),
        )

        logger.info(
            f"[DECREE TRACKER] Primary: {len(primary_results)} chunk(s) | "
            f"Amendments: {len(amendment_results)} decree(s)"
        )

        # Stage 3: amendment chain resolution
        timeline = self._build_amendment_timeline(primary_results, amendment_results, article_number)

        # Stage 4: LLM synthesis
        context = self._format_context(primary_results, amendment_results, timeline)
        answer = await self._synthesize(query, context, conversation_history, meta["label"])

        # Stage 5: attach timeline to response
        return {
            "answer": answer,
            "amendment_timeline": timeline,
            "has_recent_amendments": len(amendment_results) > 0,
            "statute": meta["label"],
            "article_number": article_number,
            "sources": primary_results + amendment_results,
        }

    # ------------------------------------------------------------------ #
    # Stage 1: Article number extraction                                   #
    # ------------------------------------------------------------------ #

    def _extract_article_number(self, query: str) -> Optional[str]:
        """
        Extract Arabic or numeric article references from the query.
        Returns a string (e.g. "5") or None if not found.
        """
        import re

        # Arabic ordinal → digit mapping
        AR_ORDINALS = {
            "الأولى": "1", "الأول": "1", "الثانية": "2", "الثاني": "2",
            "الثالثة": "3", "الثالث": "3", "الرابعة": "4", "الرابع": "4",
            "الخامسة": "5", "الخامس": "5", "السادسة": "6", "السادس": "6",
            "السابعة": "7", "السابع": "7", "الثامنة": "8", "الثامن": "8",
            "التاسعة": "9", "التاسع": "9", "العاشرة": "10", "العاشر": "10",
        }

        # Check Arabic ordinal after المادة
        for ar, digit in AR_ORDINALS.items():
            if ar in query:
                return digit

        # Check numeric: المادة 5  /  Article 5  /  Art. 5
        m = re.search(r"(?:المادة|article|art\.?)\s*(\d+)", query, re.IGNORECASE)
        if m:
            return m.group(1)

        return None  # document-level query, retrieve overview + top chunks

    # ------------------------------------------------------------------ #
    # Stage 2A: Primary statute retrieval                                  #
    # ------------------------------------------------------------------ #

    async def _retrieve_primary(self, canonical_id: str, article_number: Optional[str]) -> list:
        """
        Retrieve the article (or overview + top 5 chunks) from the primary statute.
        Uses exact metadata filter — no semantic drift.
        """
        must_conditions = [
            FieldCondition(key="document_id", match=MatchValue(value=canonical_id)),
            FieldCondition(key="status",      match=MatchValue(value="in_force")),
        ]

        if article_number:
            must_conditions.append(
                FieldCondition(key="article_number", match=MatchValue(value=article_number))
            )
            limit = 3   # exact article + adjacent chunks
        else:
            limit = 8   # broader document scan

        results = self.qdrant.scroll(
            collection_name=COLLECTION,
            scroll_filter=Filter(must=must_conditions),
            limit=limit,
            with_payload=True,
        )[0]

        return results

    # ------------------------------------------------------------------ #
    # Stage 2B: Amendment retrieval                                        #
    # ------------------------------------------------------------------ #

    async def _retrieve_amendments(self, canonical_id: str, monitor_from_year: int) -> list:
        """
        Retrieve any decree/law that:
        - amended_by / supersedes / superseded_by references this canonical_id, OR
        - explicitly references canonical_id in related_canonical_ids
        AND was issued from monitor_from_year onward.
        """
        amendment_filter = Filter(
            must=[
                FieldCondition(key="year", range=Range(gte=monitor_from_year)),
            ],
            should=[
                FieldCondition(key="amended_by",            match=MatchAny(any=[canonical_id])),
                FieldCondition(key="supersedes",            match=MatchValue(value=canonical_id)),
                FieldCondition(key="superseded_by",         match=MatchValue(value=canonical_id)),
                FieldCondition(key="related_canonical_ids", match=MatchAny(any=[canonical_id])),
            ],
            minimum_should=1,
        )

        results = self.qdrant.scroll(
            collection_name=COLLECTION,
            scroll_filter=amendment_filter,
            limit=20,       # capture all amendments in range
            with_payload=True,
        )[0]

        # Sort chronologically (oldest first)
        results.sort(key=lambda r: (r.payload.get("year", 0), r.payload.get("effective_date", "")))
        return results

    # ------------------------------------------------------------------ #
    # Stage 3: Amendment chain resolution                                  #
    # ------------------------------------------------------------------ #

    def _build_amendment_timeline(
        self,
        primary: list,
        amendments: list,
        article_number: Optional[str],
    ) -> list[dict]:
        """
        Build a chronological amendment timeline for the article or document.
        Each entry represents one change event.
        """
        timeline = []

        # Add the original enactment as the first entry
        for r in primary:
            if r.payload.get("article_number") == (article_number or "overview"):
                timeline.append({
                    "event": "ENACTED",
                    "date": r.payload.get("effective_date", "Unknown"),
                    "document_id": r.payload.get("document_id"),
                    "title": r.payload.get("title_ar") or r.payload.get("title_en"),
                    "status": r.payload.get("status", "in_force"),
                    "note": r.payload.get("amendment_note"),
                })
                break

        # Add each amending decree
        for r in amendments:
            p = r.payload
            event_type = "AMENDED"
            if p.get("supersedes") == primary[0].payload.get("document_id") if primary else False:
                event_type = "SUPERSEDED"
            elif p.get("status") == "repealed":
                event_type = "REPEALED"

            timeline.append({
                "event": event_type,
                "date": p.get("effective_date") or str(p.get("year", "Unknown")),
                "document_id": p.get("document_id"),
                "title": p.get("title_ar") or p.get("title_en"),
                "issuing_authority": p.get("issuing_authority"),
                "amendment_note": p.get("amendment_note"),
                "status": p.get("status"),
            })

        return sorted(timeline, key=lambda e: e.get("date", ""))

    # ------------------------------------------------------------------ #
    # Stage 4: LLM synthesis                                               #
    # ------------------------------------------------------------------ #

    def _format_context(self, primary: list, amendments: list, timeline: list) -> str:
        blocks = []

        blocks.append("=== PRIMARY STATUTE ===")
        for i, r in enumerate(primary, 1):
            p = r.payload
            blocks.append(
                f"[{i}] {p.get('title_en','')}"
                f" — Article {p.get('article_number','')}"
                f" (status: {p.get('status','')})\n"
                f"{p.get('text_arabic','')}\n"
                f"{p.get('text_english','')}"
            )

        if amendments:
            blocks.append("\n=== AMENDING DECREES (2025–present) ===")
            for i, r in enumerate(primary, len(primary) + 1):
                p = r.payload
                blocks.append(
                    f"[{i}] {p.get('title_ar','')} ({p.get('year','')})"
                    f" — {p.get('issuing_authority','')}\n"
                    f"Amendment note: {p.get('amendment_note','N/A')}\n"
                    f"{p.get('text_arabic','')}"
                )

        if timeline:
            blocks.append("\n=== AMENDMENT TIMELINE ===")
            for entry in timeline:
                blocks.append(
                    f"• {entry['date']} | {entry['event']} | {entry.get('title','')}"
                    + (f" — {entry['amendment_note']}" if entry.get("amendment_note") else "")
                )

        return "\n\n".join(blocks)

    async def _synthesize(
        self, query: str, context: str, history: list, statute_label: str
    ) -> str:
        system_prompt = f"""أنت مساعد قانوني متخصص في {statute_label} والمراسيم المعدِّلة له.

قواعد الإجابة:
1. اعتمد حصراً على النصوص القانونية في السياق المقدَّم.
2. إذا كانت المادة معدَّلة، اذكر النص الأصلي ثم النص المعدَّل مع تاريخ التعديل.
3. إذا كانت المادة ملغاة، نبِّه المستخدم صراحةً قبل أي شيء آخر.
4. أرفق دائماً جدولاً زمنياً موجزاً للتعديلات في نهاية إجابتك.
5. استشهد بالمصادر بالصيغة [N].
6. إذا لم تجد نصاً كافياً في السياق، قل ذلك صراحةً ولا تخمِّن.

You are a legal assistant specialising in {statute_label} and its amending decrees.
Answer in the same language as the user's query.
Always surface the amendment timeline at the end of your answer."""

        messages = [{"role": "system", "content": system_prompt}]
        for turn in history[-4:]:  # last 2 turns
            messages.append({"role": "user",      "content": turn["query"]})
            messages.append({"role": "assistant", "content": turn["answer"]})
        messages.append({
            "role": "user",
            "content": f"[LEGAL CONTEXT]\n{context}\n\n[QUERY]\n{query}"
        })

        response = await self.llm.chat.completions.create(
            model="qwen2.5:7b",
            messages=messages,
            stream=False,
        )
        return response.choices[0].message.content
```

### 4.2 Supervisor Integration

```python
# backend/app/main_orchestrator.py  (patch — add before existing routing logic)

from app.agents.decree_tracker.watchlist import detect_watchlist_statute
from app.agents.decree_tracker.agent import DecreeTrackerAgent

# Initialise once at startup
decree_tracker = DecreeTrackerAgent(qdrant_client, retrieval_router, llm_client)

@app.post("/api/query")
async def query_endpoint(request: QueryRequest):
    query   = request.query
    user_id = request.user_id
    history = await get_conversation_history(request.session_id, last_n=4)

    # --- NEW: watchlist check before supervisor routing ---
    watchlist_hit = detect_watchlist_statute(query)
    if watchlist_hit:
        logger.info(f"[SUPERVISOR] Decree tracker triggered: {watchlist_hit}")
        result = await decree_tracker.run(query, watchlist_hit, history)
        await save_turn(request.session_id, query, result["answer"])
        return result

    # --- existing supervisor routing continues below ---
    route = supervisor.route(query)
    ...
```

### 4.3 Response Schema

The `decree_tracker` returns a richer response object than other agents:

```python
# Response shape (TypedDict)
class DecreeTrackerResponse(TypedDict):
    answer:               str              # LLM-synthesized answer
    statute:              str              # "Investment Law No. 18/1971"
    article_number:       str | None       # "5" or None for document-level
    has_recent_amendments: bool            # True if any 2025+ decrees found
    amendment_timeline:   list[dict]       # chronological amendment events
    sources:              list             # all Qdrant points used
```

The frontend renders `amendment_timeline` as a collapsible timeline widget and shows a `⚠️ Recently Amended` badge when `has_recent_amendments == True`.

---

## 5. Supervisor Routing Logic Summary

```
Query arrives
    │
    ▼
detect_watchlist_statute(query)
    │
    ├── HIT  →  decree_tracker.run(query, canonical_id)
    │               ├── retrieves primary statute article
    │               ├── retrieves all amendments ≥ monitor_from_year
    │               ├── builds amendment timeline
    │               └── synthesizes with temporal awareness
    │
    └── MISS →  supervisor.route(query)  [existing logic unchanged]
                    ├── legal_research      (general legal queries)
                    ├── sector_advisory     (business/investment guides)
                    └── formation_advisor   (company setup)
```

---

## 6. Extending the Watchlist

To add a new statute (e.g., Tax Evasion Law 25/2003) for full amendment tracking:

```python
# backend/app/agents/decree_tracker/watchlist.py — add entry, no code changes needed

STATUTE_WATCHLIST["SYR_LAW_25_2003"] = {
    "label": "Tax Evasion Law No. 25/2003",
    "triggers_ar": ["قانون 25", "قانون التهرب الضريبي", "قانون 25 لعام 2003"],
    "triggers_en": ["law 25", "tax evasion law", "law 25/2003"],
    "priority": "HIGH",
    "monitor_from_year": 2020,
    "always_check_status": True,
}
```

The same agent handles it automatically — no new agent, no new routing rule.

---

## 7. Frontend Amendment Timeline Widget

```javascript
// frontend/src/lib/components/AmendmentTimeline.svelte
// Renders the amendment_timeline array from decree_tracker responses

{#if response.has_recent_amendments}
  <div class="amendment-warning">
    ⚠️ هذه المادة شهدت تعديلات حديثة — راجع الجدول الزمني أدناه
  </div>
{/if}

<details class="amendment-timeline">
  <summary>الجدول الزمني للتعديلات ({response.amendment_timeline.length})</summary>
  <ol>
    {#each response.amendment_timeline as event}
      <li class="timeline-event event-{event.event.toLowerCase()}">
        <span class="date">{event.date}</span>
        <span class="badge">{event.event}</span>
        <span class="title">{event.title}</span>
        {#if event.amendment_note}
          <p class="note">{event.amendment_note}</p>
        {/if}
      </li>
    {/each}
  </ol>
</details>
```

---

## 8. Qdrant Payload Requirements

For the amendment retrieval to work correctly, all 2025/2026 decree points in `sovereign_legal_nodes` **must** have these payload fields populated during ingestion:

| Field | Required Value | Source |
|---|---|---|
| `amended_by` | `["SYR_DECREE_18_1971"]` | Manifest `article_overrides` |
| `supersedes` | `"SYR_DECREE_18_1971"` | Manifest `supersedes` field |
| `related_canonical_ids` | includes `"SYR_DECREE_18_1971"` | Manifest `related_legislation` |
| `year` | `2025` or `2026` (integer) | Extracted from `effective_date` |
| `effective_date` | ISO 8601 string | Manifest `effective_date` |
| `amendment_note` | Human-readable description | Manifest `amendment_note` |
| `status` | `"in_force"` / `"repealed"` | Manifest `status` |

Run a Qdrant payload audit to verify coverage before deploying the agent:

```bash
docker compose exec backend python3 - << 'EOF'
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchAny, Range

q = QdrantClient("http://qdrant:6333")

# Find all 2025+ decrees that reference Law 18
hits = q.scroll(
    collection_name="sovereign_legal_nodes",
    scroll_filter=Filter(
        must=[FieldCondition(key="year", range=Range(gte=2025))],
        should=[
            FieldCondition(key="amended_by", match=MatchAny(any=["SYR_DECREE_18_1971"])),
            FieldCondition(key="related_canonical_ids", match=MatchAny(any=["SYR_DECREE_18_1971"])),
        ],
        minimum_should=1,
    ),
    limit=50,
    with_payload=True,
)[0]

print(f"Amendments found: {len(hits)}")
for h in hits:
    print(f"  {h.payload.get('document_id')} | {h.payload.get('year')} | {h.payload.get('amendment_note','—')}")
EOF
```

If the result is 0, the 2026 decrees need their `amended_by` / `related_canonical_ids` fields populated in the manifest before re-ingesting.

---

## 9. Implementation Checklist

- [ ] Create `backend/app/agents/decree_tracker/` directory
- [ ] Add `__init__.py`, `watchlist.py`, `agent.py`
- [ ] Patch `main_orchestrator.py` — add watchlist check before supervisor routing
- [ ] Run Qdrant payload audit (Section 8) — verify 2025/2026 decrees have `amended_by` set
- [ ] If audit returns 0: update `legislation_master.json` to add `related_canonical_ids` to relevant 2026 decrees, then re-ingest
- [ ] Add `AmendmentTimeline.svelte` component to frontend
- [ ] Add `⚠️ Recently Amended` badge to chat message renderer
- [ ] Update `ARCHITECTURE.md` Section 7 (Orchestrator Architecture) to document the new agent
- [ ] Add `decree_tracker` eval cases to `data/eval_results.json` golden dataset
- [ ] Test with: `ما نص المادة الخامسة من قانون الاستثمار رقم 18؟`

---

*This document is part of the Syrian Legal AI architecture. Update whenever the watchlist, retrieval strategy, or amendment schema changes.*
