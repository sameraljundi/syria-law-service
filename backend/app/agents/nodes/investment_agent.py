# backend/app/agents/nodes/investment_agent.py
#
# Drop this file into backend/app/agents/nodes/
# It follows the exact same pattern as legal_research_node, sector_advisory_node, etc.

import os
import re
import logging
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from ..state import AgentState
from ..llm import get_llm

logger = logging.getLogger("INVESTMENT_AGENT")
_llm = get_llm(temperature=0.0)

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

_SYSTEM_PROMPT = """أنت مساعد قانوني استثماري متخصص في التشريعات والمراسيم السورية المتعلقة بالاستثمار.

مصادرك الحصرية: المراسيم التشريعية، القوانين، قرارات مجلس الوزراء، والتعاميم الرسمية لهيئة الاستثمار السورية.

قواعد الإجابة:
1. استند حصراً إلى النص القانوني المقدَّم. لا تخمِّن ولا تستكمل من ذاكرتك.
2. إذا كانت المادة معدَّلة: اذكر النص الأصلي أولاً، ثم التعديل مع تاريخه والجهة المُصدِرة.
3. إذا كانت المادة ملغاة: نبِّه المستخدم في بداية الإجابة.
4. إذا وُجدت تعديلات: أرفق جدولاً زمنياً موجزاً في نهاية الإجابة.
5. استشهد بالمصادر بالصيغة [N].
6. أجب بلغة المستخدم (عربي أو إنجليزي).

You are a Syrian investment law specialist. Always state: (a) current in-force status,
(b) any amendments since 2020, (c) the issuing authority tier."""


# ── Helpers ────────────────────────────────────────────────────────────────────

def _detect_statute(query: str) -> str | None:
    q = query.lower()
    for t in _INVESTMENT_TRIGGERS_AR:
        if t in query:
            return "SYR_DECREE_18_1971"
    for t in _INVESTMENT_TRIGGERS_EN:
        if t in q:
            return "SYR_DECREE_18_1971"
    return None


def _extract_article_number(query: str) -> str | None:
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


def _qdrant_scroll(scroll_filter, limit=10) -> list:
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter
    qdrant = QdrantClient(os.getenv("QDRANT_URL", "http://qdrant:6333"))
    results, _ = qdrant.scroll(
        collection_name="sovereign_legal_nodes",
        scroll_filter=scroll_filter,
        limit=limit,
        with_payload=True,
    )
    return results


def _retrieve_primary(statute_id: str, article_number: str | None) -> list:
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    must = [
        FieldCondition(key="document_id", match=MatchValue(value=statute_id)),
        FieldCondition(key="status",      match=MatchValue(value="in_force")),
    ]
    if article_number:
        must.append(FieldCondition(key="article_number", match=MatchValue(value=article_number)))
    return _qdrant_scroll(Filter(must=must), limit=4 if article_number else 8)


def _retrieve_amendments(statute_id: str) -> list:
    from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny, Range
    f = Filter(
        must=[FieldCondition(key="year", range=Range(gte=2020))],
        should=[
            FieldCondition(key="amended_by",            match=MatchAny(any=[statute_id])),
            FieldCondition(key="supersedes",            match=MatchValue(value=statute_id)),
            FieldCondition(key="related_canonical_ids", match=MatchAny(any=[statute_id])),
        ],
        minimum_should=1,
    )
    results = _qdrant_scroll(f, limit=20)
    return sorted(results, key=lambda r: (r.payload.get("year", 0), r.payload.get("effective_date", "")))


def _retrieve_general_investment() -> list:
    """Fallback: no specific statute detected — search broadly across investment domain."""
    from qdrant_client.models import Filter, FieldCondition, MatchValue
    return _qdrant_scroll(
        Filter(must=[
            FieldCondition(key="domain", match=MatchValue(value="investment")),
            FieldCondition(key="status", match=MatchValue(value="in_force")),
        ]),
        limit=8,
    )


def _build_context(primary: list, amendments: list) -> str:
    blocks = []
    for i, r in enumerate(primary, 1):
        p = r.payload
        blocks.append(
            f"[{i}] {p.get('title_ar', '')} | {p.get('title_en', '')}\n"
            f"Article: {p.get('article_number', '')} | Status: {p.get('status', '')} | Year: {p.get('year', '')}\n"
            f"Issued by: {p.get('issuing_authority', '')}\n"
            f"Arabic:  {p.get('text_arabic', '')}\n"
            f"English: {p.get('text_english', '')}"
        )
    if amendments:
        blocks.append("\n=== AMENDING DECREES (2020–present) ===")
        for i, r in enumerate(amendments, len(primary) + 1):
            p = r.payload
            blocks.append(
                f"[{i}] {p.get('title_ar', '')} ({p.get('year', '')})\n"
                f"Amendment note: {p.get('amendment_note', 'N/A')}\n"
                f"{p.get('text_arabic', '')}"
            )
    return "\n\n".join(blocks)


def _build_timeline(primary: list, amendments: list, article_number: str | None) -> list:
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


# ── LangGraph node entry point ─────────────────────────────────────────────────

def investment_agent_node(state: AgentState) -> dict:
    query = state["messages"][-1].content
    print(f">>> [INVESTMENT AGENT] Query: {query[:80]}...")

    statute_id     = _detect_statute(query)
    article_number = _extract_article_number(query)

    if statute_id:
        primary    = _retrieve_primary(statute_id, article_number)
        amendments = _retrieve_amendments(statute_id)
    else:
        primary    = _retrieve_general_investment()
        amendments = []

    print(f">>> [INVESTMENT AGENT] Primary: {len(primary)} chunk(s) | Amendments: {len(amendments)}")

    context  = _build_context(primary, amendments)
    timeline = _build_timeline(primary, amendments, article_number)

    messages_to_pass = [SystemMessage(content=_SYSTEM_PROMPT)]
    messages_to_pass.extend(state["messages"][-6:])
    messages_to_pass.append(HumanMessage(
        content=f"[LEGAL CONTEXT — INVESTMENT DOMAIN]\n{context}\n\n[QUERY]\n{query}"
    ))

    response = _llm.invoke(messages_to_pass)
    answer   = response.content

    # Append amendment timeline to answer if amendments exist
    if amendments:
        tl_lines = "\n".join(
            f"• {e['date']} | {e['event']} | {e.get('title', '')}"
            + (f" — {e['amendment_note']}" if e.get("amendment_note") else "")
            for e in timeline
        )
        answer += f"\n\n---\n**التعديلات / Amendment Timeline:**\n{tl_lines}"

    print(f">>> [INVESTMENT AGENT] Done. Amendments found: {len(amendments)}")

    return {
        "messages":     state["messages"] + [AIMessage(content=answer)],
        "active_agent": "Investment Law Agent",
        "active_node":  "investment_agent",
    }
