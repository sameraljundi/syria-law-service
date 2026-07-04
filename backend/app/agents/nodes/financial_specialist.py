# backend/app/agents/nodes/financial_specialist.py

import re
from langchain_core.messages import AIMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from app.tools.tax_calculator import calculate_law18_benefits
from app.tools.kyc_generator import generate_kyc_checklist
from app.tools.roi_calculator import calculate_roi_projection
from app.agents.utils import get_persona_messages, memory_preamble

print(">>> [FINANCE WORKER] Initializing Tax & KYC Logic Modules...")

_llm = get_llm()


def financial_specialist_node(state: AgentState) -> dict:
    query = state["messages"][-1].content.lower()
    lang = state.get("user_lang", "en")

    # Build conversation with investor persona system message prepended
    persona_messages = get_persona_messages(state["messages"])
    
    print(f">>> [FINANCE] Executing Tools for query: {query}")

    capital_usd = 0.0
    q = query

    # Shorthand millions: "5m", "$5m", "5 million", "$5 million"
    m = re.search(r'[\$]?\s*(\d+(?:\.\d+)?)\s*m(?:illion)?\b', q)
    if m:
        capital_usd = float(m.group(1)) * 1_000_000
    else:
        # Shorthand billions: "1b", "1 billion"
        m = re.search(r'[\$]?\s*(\d+(?:\.\d+)?)\s*b(?:illion)?\b', q)
        if m:
            capital_usd = float(m.group(1)) * 1_000_000_000
        else:
            # Explicit dollar amounts: "$5,000,000" or "$500000" (must have $ or "usd")
            m = re.search(r'[\$](\d[\d,]*)', q) or re.search(r'(\d[\d,]+)\s*usd', q)
            if m:
                capital_usd = float(m.group(1).replace(',', ''))

    is_foreign = "foreign" in query or "transfer" in query
    sector = "power" if "power" in query else "general"
    
    zone = ""
    for z in ["adra", "hassia", "sheikh najjar", "industrial city", "development"]:
        if z in query:
            zone = z
            break

    if capital_usd == 0.0:
        capital_note = (
            "\n\n> ℹ️ No capital amount was specified. "
            "Re-submit with an amount (e.g. '$5 million') for a personalised tax and ROI projection."
        )
    else:
        capital_note = ""

    # 2. Execute Deterministic Tools
    tax_data = calculate_law18_benefits(capital_usd, sector, zone)
    roi_data = calculate_roi_projection(capital_usd, tax_data['projected_revenue'], tax_data['holiday_duration_years'], tax_data['tax_discount_ratio'])
    kyc_data = generate_kyc_checklist(is_foreign, capital_usd)
    
    # 3. Format Response
    if lang == "en":
        capital_line = (
            f"Based on a capital injection of **${capital_usd:,.0f}**"
            if capital_usd > 0
            else "No capital amount specified — showing general Law 18 framework"
        )
        response_text = (
            f"### Financial Structuring & Tax Analysis\n\n"
            f"{capital_line}, here is your projected Law 18 financial profile:\n\n"
            f"- **Zone Designation:** {tax_data['zone_type']}\n"
            f"- **Tax Holiday Duration:** {tax_data['holiday_duration_years']} years\n"
            f"- **Standard Corporate Tax:** {tax_data['base_rate_applied']}\n"
            f"- **Law 18 Applied Tax:** {tax_data['law18_rate_applied']}\n"
            f"- **Projected Annual Tax Savings:** ${tax_data['annual_savings_usd']:,.2f}\n"
            f"- **Customs Exemption Status:** {tax_data['customs_status']}\n\n"
            f"### ROI & Investment Projection (Over Tax Holiday)\n\n"
            f"- **Standard Break-even:** {roi_data['break_even_standard_years']} years\n"
            f"- **Law 18 Break-even:** {roi_data['break_even_law18_years']} years ({roi_data['break_even_acceleration_years']} years faster)\n"
            f"- **Standard NPV:** ${roi_data['npv_standard_usd']:,.2f}\n"
            f"- **Law 18 NPV:** ${roi_data['npv_law18_usd']:,.2f}\n"
            f"- **Total Tax Savings over Holiday:** ${roi_data['total_tax_savings_over_holiday']:,.2f}\n\n"
            f"### Required KYC & Compliance Checklist\n\n"
            f"To proceed with this setup, the following documentation is required:\n"
        )
        for item in kyc_data:
            response_text += f"\n- {item}"
        response_text += capital_note
    else:
        capital_line = (
            f"بناءً على رأس مال قدره **${capital_usd:,.0f}**"
            if capital_usd > 0
            else "لم يتم تحديد مبلغ رأس المال — يعرض الإطار العام لقانون 18"
        )
        response_text = (
            f"### التحليل المالي والضريبي\n\n"
            f"{capital_line}، إليك ملف الحوافز الخاص بك:\n\n"
            f"- **المنطقة:** {tax_data['zone_type']}\n"
            f"- **مدة الإعفاء الضريبي:** {tax_data['holiday_duration_years']} سنوات\n"
            f"- **الضريبة القياسية:** {tax_data['base_rate_applied']}\n"
            f"- **ضريبة قانون 18 المطبقة:** {tax_data['law18_rate_applied']}\n"
            f"- **الوفورات الضريبية السنوية:** ${tax_data['annual_savings_usd']:,.2f}\n\n"
            f"### العائد على الاستثمار\n\n"
            f"- **نقطة التعادل (قياسي):** {roi_data['break_even_standard_years']} سنوات\n"
            f"- **نقطة التعادل (قانون 18):** {roi_data['break_even_law18_years']} سنوات\n"
            f"- **إجمالي الوفورات الضريبية خلال فترة الإعفاء:** ${roi_data['total_tax_savings_over_holiday']:,.2f}\n\n"
            f"### قائمة متطلبات الامتثال والوثائق\n\n"
        )
        for item in kyc_data:
            response_text += f"- {item}\n"

    # Pass the structured data to the LLM for an investor-grade narrative
    llm_prompt = (
        f"Here is the raw financial analysis for the investor's query.\n\n"
        f"Query: {query}\n\n"
        f"Deterministic tool output:\n{response_text}\n\n"
        f"Rewrite this as a concise, strategic briefing for a sophisticated investor. "
        f"Keep all numbers exact. {'Respond in Arabic.' if lang == 'ar' else 'Respond in English.'}"
        f"{memory_preamble(state.get('memory_context', ''))}"
    )
    try:
        llm_response = _llm.invoke(persona_messages + [HumanMessage(content=llm_prompt)])
        final_content = llm_response.content
    except Exception as e:
        print(f">>> [FINANCE] LLM narrative failed ({e}), returning structured output directly")
        final_content = response_text

    return {
        "messages": [AIMessage(content=final_content)],
        "active_node": "Analysis Complete",
        "capital_size_usd": capital_usd,
        "structured_data": {
            "type": "financial_roi",
            "tax_data": tax_data,
            "roi_data": roi_data,
            "kyc_data": kyc_data
        }
    }