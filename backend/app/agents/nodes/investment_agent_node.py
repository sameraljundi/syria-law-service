# backend/app/agents/nodes/investment_agent.py
#
# LangGraph node for the investment_agent route.
# Mirrors the pattern used by legal_research, sector_advisory, etc.
# The supervisor sets next_node="investment_agent"; the graph calls this node.

import logging
from ..state import AgentState
from ..llm import get_llm
from ingestion.retrieval_router import RetrievalRouter
from qdrant_client import QdrantClient
import os, re, asyncio

logger = logging.getLogger("INVESTMENT_AGENT")

# ── Registry (inline — avoids circular imports from app.agents.investment_agent) ──
_INVESTMENT_TRIGGERS_AR = [
    "قانون 18", "قانون الاستثمار", "18 لعام 1971", "18 لعام 2021",
    "هيئة الاستثمار", "المجلس الأعلى للاستثمار",
    "مركز التحكيم", "التحكيم الاستثماري",
    "ضمانات الاستثمار", "حوافز الاستثمار", "إعفاء ضريبي",
]
_INVESTMENT_TRIGGERS_EN = [
    "law 18", "investment law", "investment authority", "sia",
    "investment arbitration", "siac", "investment guarantee",
]

_STATUTE_IDS = ["SYR_DECREE_18_1971"]   # extend as more investment laws are ingested

_SYSTEM_PROMPT = """أنت مساعد قانوني استثماري متخصص في التشريعات والمراسيم السورية المتعلقة بالاستثمار.

مصادرك الحصرية: المراسيم التشريعية، القوانين، قرارات مجلس الوزراء، والتعاميم الرسمية.

قواعد الإجابة:
1. استند حصراً إلى النص القانوني المقدَّم. لا تخمِّن.
2. إذا كانت المادة معدَّلة، اذكر النص الأصلي ثم التعديل مع تاريخه.
3. إذا كانت المادة ملغاة، نبِّه في أول السطر.
4. أرفق ملخص التعديلات الزمنية في نهاية الإجابة إذا وُجدت تعديلات.
5. استشهد بالمصادر بالصيغة [N].
6. أجب بلغة المستخدم (العربية أو الإنجليزية).

You are a Syrian investment law specialist. Always state: (a) current status, (b) amendments since 2020, (c) issuing authority."""

_llm = get_llm(temperature=0.0)

# ── Helpers ────────────────────────────────────────────────────────────────────

def _extract_article_number(query: str):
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


def _detect_statute(query: str):
    q = query.lower()
    for t in _INVESTMENT_TRIGGERS_AR:
        if t in query:
            return "SYR_DECREE_18_1971"
    for t in _INVESTMENT_TRIGGERS_EN:
        if t in q:
            return "SYR_DECREE_18_1971"
    return None   # general investment query


def _qdrant_scroll(collection, scroll_filter, limit=10):
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter
    qdrant = QdrantClient(os.getenv("QDRANT_URL", "http://qdrant:6333"))
    results, _ = qdrant.scroll(
        collection_name=collection,
        scroll_filter=scroll_filter,
        limit=limit,
        with_payload=True,
    )
    return results


def _retrieve_primary(statute_id, article_number):
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    must = [
        FieldCondition(key="document_id", match=MatchValue(value=statute_id)),
        FieldCondition(key="status",      match=MatchValue(value="in_force")),
    ]
    if article_number:
        must.append(FieldCondition(key="article_number", match=MatchValue(value=article_number)))
    return _qdrant_scroll("sovereign_legal_nodes", Filter(must=must), limit=4 if article_number else 8)


def _retrieve_amendments(statute_id):
    from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny, Range
    if not statute_id:
        return []
    f = Filter(
        must=[FieldCondition(key="year", range=Range(gte=2020))],
        should=[
            FieldCondition(key="amended_by",            match=MatchAny(any=[statute_id])),
            FieldCondition(key="supersedes",            match=MatchValue(value=statute_id)),
            FieldCondition(key="related_canonical_ids", match=MatchAny(any=[statute_id])),
        ],
        minimum_should=1,
    )
    results = _qdrant_scroll("sovereign_legal_nodes", f, limit=20)
    return sorted(results, key=lambda r: (r.payload.get("year", 0), r.payload.get("effective_date", "")))


def _build_context(primary, amendments):
    blocks = []
    for i, r in enumerate(primary, 1):
        p = r.payload
        blocks.append(
            f"[{i}] {p.get('title_ar','')} | {p.get('title_en','')}"
            f"\nArticle {p.get('article_number','')} | Status: {p.get('status','')} | Year: {p.get('year','')}"
            f"\nIssued by: {p.get('issuing_authority','')}"
            f"\nArabic: {p.get('text_arabic','')}"
            f"\nEnglish: {p.get('text_english','')}"
        )
    if amendments:
        blocks.append("\n=== AMENDING DECREES (2020–present) ===")
        for i, r in enumerate(amendments, len(primary)+1):
            p = r.payload
            blocks.append(
                f"[{i}] {p.get('title_ar','')} ({p.get('year','')})"
                f"\nAmendment note: {p.get('amendment_note', 'N/A')}"
                f"\n{p.get('text_arabic','')}"
            )
    return "\n\n".join(blocks)


def _build_timeline(primary, amendments, article_number):
    timeline = []
    for r in primary:
        if r.payload.get("article_number") in (article_number, "overview", None):
            timeline.append({
                "event":  "ENACTED",
                "date":   r.payload.get("effective_date", "Unknown"),
                "title":  r.payload.get("title_ar") or r.payload.get("title_en"),
                "status": r.payload.get("status"),
            })
            break
    for r in amendments:
        p = r.payload
        timeline.append({
            "event":          "AMENDED" if p.get("status") != "repealed" else "REPEALED",
            "date":           p.get("effective_date") or str(p.get("year", "?")),
            "title":          p.get("title_ar") or p.get("title_en"),
            "authority":      p.get("issuing_authority"),
            "amendment_note": p.get("amendment_note"),
        })
    return sorted(timeline, key=lambda e: e.get("date", ""))


# ── LangGraph node ──────────────────────────────────────────────────────────

def investment_agent_node(state: AgentState) -> dict:
    query = state["messages"][-1].content
    print(f">>> [INVESTMENT AGENT] Query: {query[:80]}...")

    statute_id     = _detect_statute(query)
    article_number = _extract_article_number(query)

    primary    = _retrieve_primary(statute_id, article_number) if statute_id else []
    amendments = _retrieve_amendments(statute_id)

    print(f">>> [INVESTMENT AGENT] Primary: {len(primary)} chunk(s) | Amendments: {len(amendments)}")

    context  = _build_context(primary, amendments)
    timeline = _build_timeline(primary, amendments, article_number)

    # Build prompt
    from langchain_core.messages import SystemMessage, HumanMessage
    messages = [SystemMessage(content=_SYSTEM_PROMPT)]
    messages.extend(state["messages"][-6:])   # last 3 turns for context
    messages.append(HumanMessage(
        content=f"[LEGAL CONTEXT — INVESTMENT DOMAIN]\n{context}\n\n[QUERY]\n{query}"
    ))

    response = _llm.invoke(messages)
    answer   = response.content

    if amendments:
        tl_lines = "\n".join(
            f"• {e['date']} | {e['event']} | {e.get('title','')} "
            + (f"— {e['amendment_note']}" if e.get("amendment_note") else "")
            for e in timeline
        )
        answer += f"\n\n---\n**التعديلات / Amendment Timeline:**\n{tl_lines}"

    from langchain_core.messages import AIMessage
    return {
        "messages": state["messages"] + [AIMessage(content=answer)],
        "active_agent": "Investment Law Agent",
        "active_node":  "investment_agent",
        "metadata": {
            "has_recent_amendments": len(amendments) > 0,
            "amendment_timeline":    timeline,
            "statute":               statute_id,
            "article_number":        article_number,
        },
    }
