# backend/app/agents/nodes/heavy_infrastructure.py

import os
import json
import urllib.request
from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from ..utils import memory_preamble, provision_citation, amendment_banner, sanitize_output_language

print(">>> [HEAVY INFRA] Initializing Infrastructure RAG + LLM Agent...")

_llm = get_llm()
_QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333")

_SYSTEM = """You are a Syrian heavy infrastructure investment specialist with expertise in:
- Law 5 of 2016 on Public-Private Partnerships (PPP)
- BOT (Build-Operate-Transfer) and BOO (Build-Own-Operate) concession frameworks
- Power generation and electricity sector investment
- Oil, gas, and petrochemical project structures
- Telecommunications licensing under the Syrian Telecommunications Commission
- Water and sanitation infrastructure concessions

Key principle: Recommend PPP/BOT/service-provision structures over direct equity ownership
where legally required or financially advantageous.

Use ONLY the legal provisions supplied when available. If a provision carries an amendment
warning (⚠️) or effective date (🗓️), reproduce that flag where you rely on it. Format your
response with markdown headers and bullet points."""

_FALLBACK = (
    "Advising PPP / BOT service provision structure over direct equity ownership "
    "pursuant to Law 5 of 2016 on Public-Private Partnerships."
)


def _qdrant_search(query_vector: list) -> list:
    payload = {
        "vector": query_vector,
        "limit": 3,
        "with_payload": True,
        "filter": {
            "must": [
                {"key": "status", "match": {"any": ["in_force", "amended"]}},
                {"key": "domain", "match": {"value": "infrastructure"}},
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


def heavy_infrastructure_node(state: AgentState) -> dict:
    query = state["messages"][-1].content
    lang = state.get("user_lang", "en")
    print(f">>> [HEAVY INFRA] Processing query in language: {lang}")

    lang_note = "Respond in Arabic (العربية)." if lang == "ar" else "Respond in English."

    # Try to retrieve PPP/infrastructure provisions from Qdrant
    context_block = ""
    try:
        from app.memory.embeddings import get_embedder
        vector = get_embedder().encode(query).tolist()
        results = _qdrant_search(vector)
        if results:
            parts = []
            for hit in results:
                p = hit.get("payload", {})
                banner = amendment_banner(p, lang)
                header = f"[{provision_citation(p, lang)}]"
                if banner:
                    header += f" {banner}"
                en = p.get("text_english", "")
                ar = p.get("text_arabic", "")
                parts.append(f"{header}\nEnglish: {en}\nArabic: {ar}")
            context_block = "\n\nRelevant Legal Provisions:\n" + "\n\n".join(parts)
            print(f">>> [HEAVY INFRA] Retrieved {len(results)} Qdrant chunks.")
        else:
            print(">>> [HEAVY INFRA] No Qdrant results — relying on LLM domain knowledge.")
    except Exception as e:
        print(f">>> [HEAVY INFRA] Qdrant search skipped ({e}) — using LLM domain knowledge only.")

    try:
        user_content = f"{query}{context_block}"
        system = f"{_SYSTEM}\n\n{lang_note}" + memory_preamble(state.get("memory_context", ""))
        response = _llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=user_content),
        ])
        content = sanitize_output_language(response.content, lang)
    except Exception as e:
        print(f">>> [HEAVY INFRA] LLM failed ({e}), using fallback")
        content = _FALLBACK

    return {"messages": [AIMessage(content=content)], "active_node": "Draft Complete"}
