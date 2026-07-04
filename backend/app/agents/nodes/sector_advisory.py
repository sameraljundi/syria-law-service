# backend/app/agents/nodes/sector_advisory.py

import os
import json
import urllib.request
from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from ..utils import memory_preamble, sanitize_output_language

print(">>> [SECTOR ADVISORY] Initializing Sector Advisory RAG + LLM Agent...")

_llm = get_llm()
_QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")

_SYSTEM = """You are a Syrian Sector Investment Advisor.
You provide strategic guidance based on the official Syrian Investment Agency (SIA) sector guides.

Key principles:
1. Advise the user on sector-specific opportunities, licensing, and regulations based strictly on the retrieved official guides.
2. If a specific law is referenced in the guide, mention it.
3. If the user asks about a sector not covered by the guides, provide general investment advice under Law 18.
4. Format your response clearly with markdown headers and bullet points.

Use ONLY the provided sector guide excerpts to answer. Do not hallucinate investment figures or rules.
"""

_FALLBACK = (
    "Please refer to the official Syrian Investment Agency sector guides for detailed opportunities."
)

def _qdrant_search(query_vector: list) -> list:
    payload = {
        "vector": query_vector,
        "limit": 5,
        "with_payload": True,
        "filter": {
            "must": [
                {"key": "domain", "match": {"value": "sector_guide"}},
            ]
        },
    }
    req = urllib.request.Request(
        f"{_QDRANT_URL}/collections/sovereign_legal_nodes/points/search",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return json.loads(resp.read().decode("utf-8")).get("result", [])

def sector_advisory_node(state: AgentState) -> dict:
    query = state["messages"][-1].content
    lang = state.get("user_lang", "en")
    print(f">>> [SECTOR ADVISORY] Processing query in language: {lang}")

    lang_note = "Respond in Arabic (العربية)." if lang == "ar" else "Respond in English."

    context_block = ""
    try:
        from app.memory.embeddings import get_embedder
        vector = get_embedder().encode(query).tolist()
        results = _qdrant_search(vector)
        if results:
            parts = []
            for hit in results:
                p = hit.get("payload", {})
                doc_id = p.get("document_id", "Unknown Guide")
                title_en = p.get("title_en", "Sector Guide")
                sector = p.get("sector", "")
                en = p.get("text_english", "")
                parts.append(f"[{title_en} ({doc_id}) - {sector.upper()}]\nExcerpt: {en}")
            context_block = "\n\nRelevant Official Sector Guide Excerpts:\n" + "\n\n".join(parts)
            print(f">>> [SECTOR ADVISORY] Retrieved {len(results)} Qdrant chunks.")
        else:
            print(">>> [SECTOR ADVISORY] No Qdrant results — relying on LLM domain knowledge.")
    except Exception as e:
        print(f">>> [SECTOR ADVISORY] Qdrant search skipped ({e}) — using LLM domain knowledge only.")

    try:
        user_content = f"{query}{context_block}"
        system = f"{_SYSTEM}\n\n{lang_note}" + memory_preamble(state.get("memory_context", ""))
        response = _llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=user_content),
        ])
        content = sanitize_output_language(response.content, lang)
    except Exception as e:
        print(f">>> [SECTOR ADVISORY] LLM failed ({e}), using fallback")
        content = _FALLBACK

    return {"messages": [AIMessage(content=content)], "active_node": "Advisory Draft Complete"}
