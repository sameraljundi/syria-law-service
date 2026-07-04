# backend/app/agents/investment_agent/registry.py

INVESTMENT_REGISTRY = {

    # ── CORE INVESTMENT STATUTES ─────────────────────────────────────────
    "statutes": {
        "SYR_DECREE_18_1971": {
            "label_ar": "المرسوم التشريعي رقم 18 لعام 1971 (الاستثمار)",
            "label_en": "Legislative Decree No. 18/1971 (Investment)",
            "triggers_ar": ["قانون 18", "المرسوم 18", "قانون الاستثمار رقم 18",
                             "مرسوم تشريعي 18", "قانون الاستثمار"],
            "triggers_en": ["law 18", "decree 18", "investment law 18",
                             "legislative decree 18"],
            "source_tier": 1,
            "monitor_from_year": 2020,
            "domains": ["investment"],
        },
        # Add future investment statutes here
        # "SYR_LAW_INVESTMENT_2021": { ... }
    },

    # ── GOVERNANCE BODIES ────────────────────────────────────────────────
    "governance": {
        "SYRIAN_INVESTMENT_AUTHORITY": {
            "label_ar": "هيئة الاستثمار السورية",
            "label_en": "Syrian Investment Authority (SIA)",
            "triggers_ar": ["هيئة الاستثمار", "هيئة الاستثمار السورية", "SIA"],
            "triggers_en": ["investment authority", "SIA", "syrian investment authority"],
            "source_tier": 3,
            "document_ids": [],          # populate with SIA circular IDs after ingestion
        },
        "SUPREME_INVESTMENT_COUNCIL": {
            "label_ar": "المجلس الأعلى للاستثمار",
            "label_en": "Supreme Investment Council",
            "triggers_ar": ["المجلس الأعلى للاستثمار", "مجلس الاستثمار الأعلى"],
            "triggers_en": ["supreme investment council", "investment council"],
            "source_tier": 2,
            "document_ids": [],
        },
    },

    # ── ARBITRATION ──────────────────────────────────────────────────────
    "arbitration": {
        "SIAC": {
            "label_ar": "مركز التحكيم التجاري الدولي السوري",
            "label_en": "Syrian International Arbitration Centre (SIAC)",
            "triggers_ar": ["مركز التحكيم", "التحكيم السوري", "التحكيم الدولي السوري",
                             "SIAC", "فض النزاعات الاستثمارية"],
            "triggers_en": ["arbitration centre", "SIAC", "investment arbitration",
                             "dispute resolution", "syrian arbitration"],
            "source_tier": 2,
            "document_ids": [],
        },
    },

    # ── BROAD INVESTMENT INTENT TRIGGERS (no specific entity) ────────────
    "general_triggers_ar": [
        "استثمار", "مستثمر", "استثمارات", "ترخيص استثماري",
        "إعفاء ضريبي", "ضمانات الاستثمار", "حوافز الاستثمار",
        "نزاع استثماري", "عقد استثماري", "مناخ الاستثمار",
    ],
    "general_triggers_en": [
        "invest", "investor", "investment", "investment license",
        "tax exemption", "investment guarantee", "investment incentive",
        "investment dispute", "investment contract", "investment climate",
    ],
}
