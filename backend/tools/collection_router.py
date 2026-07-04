"""
Shared dual-collection routing for legal corpus vs business guides.
Used by rag_search (Stack A orchestrator) and ingestion/retrieval_router.py.
"""
from __future__ import annotations

import os

COLLECTION_LEGAL = os.getenv("QDRANT_COLLECTION", "sovereign_legal_nodes")
COLLECTION_GUIDES = "business_guides"

_LEGAL_KW = {
    "قانون", "مادة", "مرسوم", "عقوبة", "محكمة", "حكم", "تشريع",
    "نظام", "لائحة", "قرار", "دستور", "عقد", "التزام", "حق",
    "law", "article", "decree", "penalty", "court", "judgment",
    "regulation", "statute", "legal", "liable", "liability",
    "rights", "obligation", "constitution", "legislation", "provision",
    "act ", "code", "section", "clause", "offence", "crime",
}

_BUSINESS_KW = {
    "استثمار", "ترخيص", "قطاع", "شركة", "بنك", "عقار", "نفط",
    "غاز", "كهرباء", "اتصالات", "تسجيل", "إجراء", "خطوات",
    "invest", "license", "sector", "company", "bank", "register",
    "procedure", "steps", "how to", "setup", "establish", "guide",
    "handbook", "banking", "real estate", "telecom", "oil", "gas",
    "electricity", "business", "incorporation", "permit", "approval",
}


def route_query(query: str) -> list[str]:
    """Return Qdrant collection names to search for this query."""
    q = query.lower()
    legal = sum(1 for kw in _LEGAL_KW if kw in q)
    business = sum(1 for kw in _BUSINESS_KW if kw in q)

    if legal > 0 and business == 0:
        return [COLLECTION_LEGAL]
    if business > 0 and legal == 0:
        return [COLLECTION_GUIDES]
    return [COLLECTION_LEGAL, COLLECTION_GUIDES]
