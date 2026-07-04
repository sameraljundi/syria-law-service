# backend/app/agents/nodes/formation_advisor.py

import re
from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from app.tools.formation_stepper import generate_formation_steps
from app.agents.utils import get_persona_messages, memory_preamble

print(">>> [FORMATION ADVISOR] Initializing Company Formation Agent...")

_llm = get_llm()

def formation_advisor_node(state: AgentState) -> dict:
    query = state["messages"][-1].content.lower()
    lang = state.get("user_lang", "en")
    
    print(f">>> [FORMATION] Executing Stepper for query: {query}")
    
    # Extract parameters
    capital_usd = 0.0
    m = re.search(r'[\$]?\s*(\d+(?:\.\d+)?)\s*m(?:illion)?\b', query)
    if m:
        capital_usd = float(m.group(1)) * 1_000_000
    else:
        m = re.search(r'[\$](\d[\d,]*)', query) or re.search(r'(\d[\d,]+)\s*usd', query)
        if m:
            capital_usd = float(m.group(1).replace(',', ''))
            
    company_type = "llc"
    if "joint stock" in query or "jsc" in query or "مساهمة" in query:
        company_type = "joint stock"
    elif "branch" in query or "فرع" in query:
        company_type = "branch"
        
    nationality = "foreign" if "foreign" in query or "أجنبي" in query else "syrian"
    sector = "power" if "power" in query or "طاقة" in query else "general"
    
    zone = ""
    for z in ["border", "coastal", "حدود", "ساحل"]:
        if z in query:
            zone = z
            break
            
    # Execute deterministic stepper
    stepper_data = generate_formation_steps(company_type, nationality, sector, capital_usd, zone)
    
    # Format deterministic output
    if lang == "en":
        response_text = (
            f"### Company Formation Checklist: {stepper_data['company_type']}\n\n"
            f"- **Investor Nationality:** {stepper_data['investor_nationality']}\n"
            f"- **Minimum Capital Required:** SYP {stepper_data['minimum_capital_syp']:,} (approx. ${stepper_data['minimum_capital_usd']:,.0f})\n"
            f"- **Capital Requirement Met:** {'Yes' if stepper_data['capital_meets_requirement'] else 'No (Please increase capital)'}\n"
            f"- **Foreign Ownership Limit:** {stepper_data['foreign_ownership_limit']}\n"
            f"- **Partners Requirement:** {stepper_data['partners_limit']}\n"
            f"- **Estimated Total Time:** {stepper_data['total_est_days']} days\n\n"
            f"#### Step-by-Step Procedure:\n"
        )
        for step in stepper_data['steps']:
            response_text += f"{step['step']}. **{step['title']}** (via {step['ministry']}) - ~{step['est_days']} days\n"
    else:
        response_text = (
            f"### قائمة التحقق لتأسيس الشركة: {stepper_data['company_type']}\n\n"
            f"- **جنسية المستثمر:** {stepper_data['investor_nationality']}\n"
            f"- **الحد الأدنى لرأس المال المطلوب:** {stepper_data['minimum_capital_syp']:,} ليرة سورية (حوالي ${stepper_data['minimum_capital_usd']:,.0f})\n"
            f"- **استيفاء متطلبات رأس المال:** {'نعم' if stepper_data['capital_meets_requirement'] else 'لا (الرجاء زيادة رأس المال)'}\n"
            f"- **حدود الملكية الأجنبية:** {stepper_data['foreign_ownership_limit']}\n"
            f"- **شروط الشركاء:** {stepper_data['partners_limit']}\n"
            f"- **الوقت الإجمالي المقدر:** {stepper_data['total_est_days']} يوماً\n\n"
            f"#### الإجراءات خطوة بخطوة:\n"
        )
        for step in stepper_data['steps']:
            response_text += f"{step['step']}. **{step['title']}** (عبر {step['ministry']}) - ~{step['est_days']} يوماً\n"
            
    # Pass to LLM to narrate
    persona_messages = get_persona_messages(state["messages"])
    llm_prompt = (
        f"Here is the company formation checklist for the investor's query.\n\n"
        f"Query: {query}\n\n"
        f"Deterministic tool output:\n{response_text}\n\n"
        f"Rewrite this as a clear, encouraging, and authoritative roadmap. Cite Decree 29/2011 for company rules. "
        f"Do not change any numbers or steps. {'Respond in Arabic.' if lang == 'ar' else 'Respond in English.'}"
        f"{memory_preamble(state.get('memory_context', ''))}"
    )
    
    try:
        llm_response = _llm.invoke(persona_messages + [HumanMessage(content=llm_prompt)])
        final_content = llm_response.content
    except Exception as e:
        print(f">>> [FORMATION] LLM narrative failed ({e}), returning structured output directly")
        final_content = response_text
        
    return {
        "messages": [AIMessage(content=final_content)],
        "active_node": "Formation Checklist Complete",
        "structured_data": {
            "type": "formation_stepper",
            "data": stepper_data
        }
    }
