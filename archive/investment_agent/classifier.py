# backend/app/agents/investment_agent/classifier.py

from enum import Enum

class InvestmentIntent(str, Enum):
    STATUTE_LOOKUP    = "statute_lookup"       # "what does article 5 of law 18 say?"
    AMENDMENT_CHECK   = "amendment_check"      # "has law 18 been amended recently?"
    GOVERNANCE_QUERY  = "governance_query"     # "what is the SIA's role?"
    ARBITRATION_QUERY = "arbitration_query"    # "how does investment arbitration work in Syria?"
    SECTOR_REGULATION = "sector_regulation"    # "what are the investment rules for banking?"
    TREATY_QUERY      = "treaty_query"         # "does Syria have a BIT with Germany?"
    GENERAL           = "general"              # broad investment question

INTENT_SIGNALS = {
    InvestmentIntent.AMENDMENT_CHECK:   ["تعديل", "تغيير", "مرسوم جديد", "آخر تعديل",
                                          "amended", "changed", "latest decree", "recent change"],
    InvestmentIntent.ARBITRATION_QUERY: ["تحكيم", "نزاع", "مركز التحكيم", "SIAC",
                                          "arbitration", "dispute", "ICSID"],
    InvestmentIntent.GOVERNANCE_QUERY:  ["هيئة الاستثمار", "مجلس الاستثمار", "SIA",
                                          "investment authority", "investment council"],
    InvestmentIntent.TREATY_QUERY:      ["اتفاقية", "معاهدة", "BIT", "دولي",
                                          "treaty", "agreement", "bilateral", "BIT"],
    InvestmentIntent.STATUTE_LOOKUP:    ["المادة", "نص", "article", "section", "provision"],
}

def classify_intent(query: str) -> InvestmentIntent:
    q = query.lower()
    for intent, signals in INTENT_SIGNALS.items():
        if any(s in q for s in signals):
            return intent
    return InvestmentIntent.GENERAL
