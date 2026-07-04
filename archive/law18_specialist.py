# backend/app/agents/nodes/law18_specialist.py

import os
import json
import urllib.request
from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from ..utils import memory_preamble, provision_citation, amendment_banner, sanitize_output_language
from app.memory.embeddings import get_embedder
from app.rag.translation_quality import assess_translation_quality

print(">>> [LAW 18 WORKER] Initializing AI Embedding Engine...")

# Shared BGE-M3 singleton — one model instance across RAG and memory
embed_model = get_embedder()
_llm = get_llm()

_SYSTEM_EN = """You are a Syrian investment law specialist with deep expertise in Law 18 of 2021 on Investment.
Using ONLY the legal provisions supplied, give the investor a clear, structured answer.
If a provision carries an amendment warning (⚠️) or effective date (🗓️), reproduce that flag where you rely on it.
Format your response with markdown headers and bullet points.
If the provisions do not cover the question, say so explicitly — do not invent rules."""

_SYSTEM_AR = """أنت متخصص في قانون الاستثمار السوري رقم 18 لعام 2021.
استخدم فقط النصوص القانونية المقدَّمة للإجابة على سؤال المستثمر بوضوح وبنية منظَّمة.
إذا حمل النص تحذير تعديل (⚠️) أو تاريخ نفاذ (🗓️) فأظهر ذلك بجانب اعتمادك عليه.
استخدم عناوين وقوائم نقطية بتنسيق markdown.
إذا لم تغطِ النصوص السؤال، وضِّح ذلك صراحةً — لا تخترع أحكاماً."""


def _build_context(search_results: list, lang: str = "en") -> str:
    parts = []
    for hit in search_results:
        p = hit.get("payload", {})
        banner = amendment_banner(p, lang)
        header = f"[{provision_citation(p, lang)}]"
        if banner:
            header += f" {banner}"
        en = p.get("text_english", "")
        ar = p.get("text_arabic", "")
        parts.append(f"{header}\nEnglish: {en}\nArabic: {ar}")
    return "\n\n".join(parts)


def _template_fallback(search_results: list, lang: str) -> str:
    """Used if the LLM call fails."""
    if lang == "ar":
        text = "### المذكرة القانونية (قانون رقم 18 لعام 2021)\n\n"
        for hit in search_results:
            p = hit.get("payload", {})
            banner = amendment_banner(p, "ar")
            suffix = f" {banner}" if banner else ""
            text += f"**{provision_citation(p, 'ar')}**{suffix}: {p.get('text_arabic', '')}\n\n"
    else:
        text = "### Statutory Legal Synthesis (Law 18 of 2021)\n\n"
        for hit in search_results:
            p = hit.get("payload", {})
            banner = amendment_banner(p, "en")
            suffix = f" {banner}" if banner else ""
            text += f"**{provision_citation(p, 'en')}**{suffix}: {p.get('text_english', '')}\n\n"
        text += "---\n*Statutory Arabic Source for Verification:*\n"
        for hit in search_results:
            text += f"> {hit.get('payload', {}).get('text_arabic', '')}\n"
    return text


def law18_specialist_node(state: AgentState) -> dict:
    lang = state.get("user_lang", "en")
    query = state["messages"][-1].content

    print(f">>> [LAW 18] Executing RAG + LLM synthesis for query: {query[:80]}...")

    search_results: list = []
    try:
        # 1. Embed query
        query_vector = embed_model.encode(query).tolist()

        # 2. Qdrant vector search
        payload = {
            "vector": query_vector,
            "limit": 3,
            "with_payload": True,
            "filter": {
                "must": [
                    {"key": "status", "match": {"any": ["in_force", "amended"]}},
                    {"key": "domain", "match": {"value": "investment"}},
                ]
            },
        }
        qdrant_url = os.getenv("QDRANT_URL", "http://qdrant:6333")
        req = urllib.request.Request(
            f"{qdrant_url}/collections/sovereign_legal_nodes/points/search",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            search_results = json.loads(resp.read().decode("utf-8")).get("result", [])

        if not search_results:
            response_text = (
                "لم يتم العثور على نصوص قانونية نشطة تتعلق بهذا الاستفسار في سجل قانون 18."
                if lang == "ar"
                else "No active statutory clauses found matching this query in the Law 18 corpus."
            )
        else:
            # 3. LLM synthesis over retrieved chunks
            context = _build_context(search_results, lang)
            system = (_SYSTEM_AR if lang == "ar" else _SYSTEM_EN) + memory_preamble(state.get("memory_context", ""))
            user_msg = (
                f"النصوص القانونية:\n{context}\n\nسؤال المستثمر: {query}"
                if lang == "ar"
                else f"Legal Provisions:\n{context}\n\nInvestor Question: {query}"
            )
            try:
                llm_response = _llm.invoke([
                    SystemMessage(content=system),
                    HumanMessage(content=user_msg),
                ])
                response_text = sanitize_output_language(llm_response.content, lang)
            except Exception as llm_err:
                print(f">>> [LAW 18] LLM synthesis failed ({llm_err}), using template fallback")
                response_text = _template_fallback(search_results, lang)

    except Exception as e:
        print(f"\n[CRITICAL REST ERROR]: {e}\n")
        response_text = "Error accessing the statutory vector index."

    return {
        "messages": [AIMessage(content=response_text)],
        "active_node": "Draft Complete",
        "translation_quality": assess_translation_quality(search_results, lang),
    }
