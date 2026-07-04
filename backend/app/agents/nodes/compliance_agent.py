# backend/app/agents/nodes/compliance_agent.py

from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from ..utils import memory_preamble, sanitize_output_language

print(">>> [COMPLIANCE] Initializing Sanctions & AML Screening Agent...")

_llm = get_llm(temperature=0.0)  # zero temp for compliance — no creative answers

_SYSTEM = """You are a specialist in Syrian investment compliance, sanctions screening, and AML due diligence.

You are expert on the following sanctions frameworks as they apply to Syria:
- **OFAC (US Treasury)**: Syrian Sanctions Regulations (31 CFR Part 542), SDN List
- **EU**: Council Regulation (EU) No 36/2012 on restrictive measures regarding Syria
- **UN Security Council**: Relevant resolutions on Syria
- **UK**: The Syria (Sanctions) (EU Exit) Regulations 2019

Your guidance principles:
1. Flag any likely prohibited activities or entities under the above regimes.
2. Identify red flags: PEPs, state-owned enterprise links, cash-intensive sectors, offshore holding structures.
3. Distinguish between prohibited activities and General Licenses or derogations that may permit engagement.
4. Advise on KYC/UBO documentation required for counterparty screening prior to transacting.
5. Always recommend engagement with a licensed sanctions compliance officer for final clearance.

⚠️ Disclaimer: Your output is informational guidance only, not legal advice. Sanctions regimes
change frequently; the investor must verify current designations before proceeding."""

_FALLBACK_EN = (
    "⚠️ **Sanctions Screening Required**\n\n"
    "Before proceeding with any Syria-related investment or transaction, all counterparties must be "
    "screened against:\n"
    "- **OFAC SDN List** (US Treasury)\n"
    "- **EU Consolidated Sanctions List**\n"
    "- **UN Security Council Consolidated List**\n\n"
    "Engage a licensed compliance officer before executing any wire transfers or entity formation."
)

_FALLBACK_AR = (
    "⚠️ **يلزم إجراء فحص العقوبات**\n\n"
    "قبل المضي في أي استثمار أو معاملة تتعلق بسوريا، يجب فحص جميع الأطراف المقابلة على:\n"
    "- قائمة OFAC SDN (وزارة الخزانة الأمريكية)\n"
    "- القائمة الموحدة للعقوبات الأوروبية\n"
    "- القائمة الموحدة لمجلس الأمن الأممي\n\n"
    "استعن بمسؤول امتثال مرخص قبل تنفيذ أي تحويلات مالية أو تأسيس كيانات."
)


def compliance_agent_node(state: AgentState) -> dict:
    query = state["messages"][-1].content
    lang = state.get("user_lang", "en")
    print(f">>> [COMPLIANCE] Screening query: {query[:80]}...")

    lang_note = "Respond in Arabic (العربية)." if lang == "ar" else "Respond in English."

    try:
        system = f"{_SYSTEM}\n\n{lang_note}" + memory_preamble(state.get("memory_context", ""))
        response = _llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=query),
        ])
        content = sanitize_output_language(response.content, lang)
    except Exception as e:
        print(f">>> [COMPLIANCE] LLM failed ({e}), using fallback")
        content = _FALLBACK_AR if lang == "ar" else _FALLBACK_EN

    return {
        "messages": [AIMessage(content=content)],
        "active_node": "Compliance Screening Complete",
    }
