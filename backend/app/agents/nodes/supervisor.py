# backend/app/agents/nodes/supervisor.py

import re
from langchain_core.messages import SystemMessage
from ..state import AgentState
from ..llm import get_llm

print(">>> [SUPERVISOR] Initializing LLM router...")
_llm = get_llm(temperature=0.0)

_ROUTES = {
    "investment_agent",
    "financial_specialist",
    "heavy_infrastructure",
    "compliance_agent",
    "legal_research",
    "sector_advisory",
    "formation_advisor",
}

_SYSTEM_PROMPT = """You are a routing agent for a Syrian legal assistant.
Evaluate the user's LATEST query, taking into account the conversation context, and classify it into exactly one of these routes:

- investment_agent     : ANY query touching Syrian investment law, decrees, governance, or arbitration —
                         Law 18/1971 articles, amendments, Syrian Investment Authority (SIA) mandate,
                         Supreme Investment Council, SIAC arbitration, investment incentives, tax exemptions,
                         investment guarantees, sector investment rules, bilateral investment treaties.
- financial_specialist : Tax calculations, KYC documents, capital transfer, banking, financial projections, UBO disclosure
- heavy_infrastructure : PPP contracts, BOT/BOO schemes, power generation, energy, oil, gas, telecom, water, infrastructure concessions
- compliance_agent     : Sanctions screening, embargo checks, OFAC/EU/UN lists, counterparty due diligence, AML risk
- sector_advisory      : Sector-specific investment guidance, opportunities, rules for banking, telecom, energy, oil, gas, real estate, or handbook
- formation_advisor    : Step-by-step company formation, incorporation, registering LLCs or joint-stock companies
- legal_research       : Any other Syrian law question — civil, criminal, commercial, labor, personal status,
                         tax, customs, administrative, constitutional, IP, named laws NOT related to investment.

Use legal_research as the default for non-investment legal queries.
Reply with ONLY the route name. No explanation, no punctuation."""

_INVESTMENT_TRIGGERS_AR = [
    "قانون 18", "قانون الاستثمار", "18 لعام 1971", "18 لعام 2021",
    "هيئة الاستثمار", "هيئة الاستثمار السورية",
    "المجلس الأعلى للاستثمار", "مجلس الاستثمار",
    "مركز التحكيم", "التحكيم الاستثماري", "SIAC",
    "ضمانات الاستثمار", "حوافز الاستثمار", "إعفاء ضريبي",
    "ترخيص استثماري", "نزاع استثماري", "مستثمر أجنبي",
]
_INVESTMENT_TRIGGERS_EN = [
    "law 18", "18/1971", "18/2021", "investment law", "law no. 18", "law no 18",
    "investment authority", "sia", "supreme investment council",
    "investment arbitration", "siac", "investment guarantee",
    "investment incentive", "investment decree", "investment permit",
    "bilateral investment treaty", "bit",
]
_OTHER_LAW_TRIGGERS = [
    "foreign ownership", "law 11/2011", "11/2011",
    "قانون الملكية الأجنبية", "الملكية الأجنبية", "ملكية أجنبية", "ملكية اجنبية",
    "تملك غير السوريين",
]
_LAW_REF_RE = re.compile(
    r"(?:law|legislative decree|decree|قانون|مرسوم)\s*(\d+)\s*/\s*(\d{4})", re.I
)
_KEYWORD_ROUTES = {
    "compliance_agent":     ["sanction", "embargo", "ofac", "sdn", "counterparty", "de-listed", "aml", "blacklist"],
    "financial_specialist": ["tax", "kyc", "document", "transfer", "bank", "ubo", "dollar", "cost", "compliance"],
    "heavy_infrastructure": ["power", "electricity", "gas", "oil", "telecom", "ppp", "bot", "boo", "concession", "water", "infrastructure"],
    "sector_advisory":      ["sector", "guide", "handbook", "banking", "real estate", "قطاع", "مصرفي", "اتصالات", "طاقة", "نفط", "غاز", "عقارات"],
    "formation_advisor":    ["formation", "establish", "register", "incorporate", "open company", "تأسيس", "تسجيل شركة", "فتح شركة"],
}
_AGENT_LABELS = {
    "investment_agent":     ("Investment Law Agent",          "Retrieving investment statutes & amendment timeline..."),
    "financial_specialist": ("Financial Controller",          "Calculating Tax Profile & Compliance Dossier..."),
    "heavy_infrastructure": ("Heavy Infrastructure Agent",    "Structuring Service & Concession Agreement..."),
    "compliance_agent":     ("Strategic Compliance Officer",  "Cross-referencing 2026 Sanctions Mandates..."),
    "sector_advisory":      ("Sector Investment Advisor",     "Analyzing Official Sector Guides..."),
    "formation_advisor":    ("Company Formation Agent",       "Drafting Incorporation Checklist..."),
    "legal_research":       ("Legal Research Specialist",     "Searching the national statutory corpus..."),
}

TAX_SIGNALS = [
    "ضريبة","ضريبي","ضريب","تهرب ضريبي","تهرب",
    "جمارك","جمركي","رسم","رسوم",
    "ضريبة الدخل","ضريبة الأرباح","ضريبة القيمة المضافة",
    "إيرادات الدولة","tax","customs","duty","VAT","income tax","tax evasion",
]
CRIMINAL_SIGNALS = [
    "جريمة","جنائي","جزائي","سجن","غرامة",
    "crime","penal","punish","felony",
]


def detect_route_domain(query: str) -> tuple[str, str | None]:
    q = query.lower()
    if sum(1 for s in TAX_SIGNALS if s in q or s in query) >= 1:
        return "legal_research", "tax"
    if sum(1 for s in CRIMINAL_SIGNALS if s in q or s in query) >= 2:
        return "legal_research", "criminal"
    return "legal_research", None


def _deterministic_route(query: str) -> str | None:
    q = query.lower().strip()
    for trigger in _OTHER_LAW_TRIGGERS:
        if trigger.lower() in q or trigger in query:
            return "legal_research"
    m = _LAW_REF_RE.search(query)
    if m:
        num = m.group(1)
        if num != "18":
            return "legal_research"
    for t in _INVESTMENT_TRIGGERS_AR:
        if t in query:
            return "investment_agent"
    for t in _INVESTMENT_TRIGGERS_EN:
        if t in q:
            return "investment_agent"
    return None


def _keyword_route(query: str) -> str:
    q = query.lower()
    for candidate, keywords in _KEYWORD_ROUTES.items():
        if any(k in q for k in keywords):
            return candidate
    if any(k in q for k in ["invest", "استثمار"]):
        return "investment_agent"
    return "legal_research"


def _match_route(raw: str) -> str | None:
    cleaned = raw.strip().lower()
    for route in _ROUTES:
        if route in cleaned:
            return route
    for token, route in [
        ("invest",   "investment_agent"),
        ("financ",   "financial_specialist"),
        ("infra",    "heavy_infrastructure"),
        ("compli",   "compliance_agent"),
        ("sector",   "sector_advisory"),
        ("format",   "formation_advisor"),
        ("research", "legal_research"),
        ("legal",    "legal_research"),
    ]:
        if token in cleaned:
            return route
    return None


def supervisor_node(state: AgentState) -> dict:
    query = state["messages"][-1].content
    print(f">>> [SUPERVISOR] Routing: {query[:80]}...")

    route = _deterministic_route(query)
    if route:
        print(f">>> [SUPERVISOR] Deterministic route: {route}")
    else:
        try:
            messages_to_pass = [SystemMessage(content=_SYSTEM_PROMPT)]
            messages_to_pass.extend(state["messages"][-10:])
            response = _llm.invoke(messages_to_pass)
            route = _match_route(response.content)
            if route is None:
                print(f">>> [SUPERVISOR] Unparseable LLM route '{response.content[:40]}', using keyword fallback")
                route = _keyword_route(query)
            else:
                import os
                log_path = "data/routing_misses.log"
                os.makedirs("data", exist_ok=True)
                with open(log_path, "a") as f:
                    f.write(f"MISS|{query.strip()}|{route}\n")
                print(f">>> [SUPERVISOR] Logged routing miss to {log_path}")
        except Exception as e:
            print(f">>> [SUPERVISOR] LLM routing failed ({e}), using keyword fallback")
            route = _keyword_route(query)

    active_agent, status_msg = _AGENT_LABELS[route]
    print(f">>> [SUPERVISOR] Routed to: {route}")

    return {
        "next_node":    route,
        "active_agent": active_agent,
        "active_node":  status_msg,
    }
