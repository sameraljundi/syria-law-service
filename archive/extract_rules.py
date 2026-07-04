import json

# From catalog_intent.py
_SECTOR_KEYWORDS = {
    "property": (
        "property", "real estate", "land", "housing", "عقار", "ملكية",
        "rental", "tenant", "tabu", "طابو", "سكن", "إسكان",
    ),
    "agriculture": (
        "agriculture", "agricultural", "farm", "farmland", "زراع", "مزارع",
        "share-crop", "فلاح",
    ),
    "manufacturing": (
        "manufacturing", "manufacture", "industrial", "factory", "صناع",
        "industry", "production",
    ),
}

_TOPIC_PACKS = {
    "property": ["PROPERTY_LAW", "HLP"],
    "foreign_ownership": ["PROPERTY_LAW"],
    "foreign_investment_property": ["INVESTMENT_LAWS", "PROPERTY_LAW", "HLP", "COMPANY_LAW"],
    "foreign_investment_agriculture": ["INVESTMENT_LAWS", "EMPLOYMENT_LAW", "PROPERTY_LAW"],
    "foreign_investment_manufacturing": ["INVESTMENT_LAWS", "COMPANY_LAW", "COMMERCIAL_LAW"],
    "foreign_investment_general": ["INVESTMENT_LAWS", "COMPANY_LAW"],
    "foreign_restrictions": ["INVESTMENT_LAWS", "FINANCE", "COURT_SYSTEM", "COMPANY_LAW", "COMMERCIAL_LAW"],
}

_PRIORITY_IDS = {
    "foreign_ownership": [
        "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
        "SYR_LAW_84_1949_CIVIL",
        "SYR_LAW_41_2004",
    ],
    "foreign_investment_property": [
        "SYR_LAW_18_2021",
        "SYR_LAW_15_2008_PROPERTY_INVESTMENT",
        "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
    ],
    "foreign_investment_agriculture": [
        "SYR_LAW_18_2021",
        "SYR_LAW_56_2004_AGRICULTURAL_RELATIONS",
    ],
    "foreign_investment_manufacturing": [
        "SYR_LAW_18_2021",
        "SYR_DECREE_57_2004",
        "SYR_DECREE_18_1971",
        "SYR_LAW_29_2011_COMPANIES",
        "SYR_DECREE_29_2011",
    ],
}

_RESTRICTED_FOR_FOREIGNERS = [
    {
        "title_en": "Legal profession",
        "reference": "Law 41/1996 (Lawyers' Code)",
        "note_en": "The legal profession is mainly restricted to Syrian nationals, with exceptions for Arab lawyers.",
        "note_ar": "مهنة المحاماة مقصورة أساساً على السوريين مع استثناءات للمحامين العرب.",
        "tags": ["profession", "legal", "foreign"],
    },
    {
        "title_en": "Accounting / auditing profession",
        "reference": "Law 23/2009",
        "note_en": "Accounting is mainly restricted to Syrian nationals; foreign participation in accounting firms capped at 49%.",
        "note_ar": "مهنة المحاسبة مقصورة أساساً على السوريين؛ مشاركة الأجانب في شركات المحاسبة محدودة.",
        "tags": ["profession", "accounting", "foreign"],
    },
    {
        "title_en": "Foreign exchange businesses",
        "reference": "Law 24/2006",
        "note_en": "Foreign participation in licensed foreign-exchange companies is limited to 25% shareholding.",
        "note_ar": "مشاركة الأجانب في شركات الصرافة المرخصة محدودة بنسبة 25%.",
        "tags": ["finance", "foreign", "investment"],
    },
]

# From law_discovery.py
COLLOQUIAL_LAW_ALIASES = {
    "SYR_LAW_41_2004": [
        "قانون الحدود", "border law", "قانون المناطق الحدودية",
        "قانون تحديد المناطق الحدودية", "Law 41/2004", "law 41/2004",
        "41/2004", "Determination of Border Areas",
    ],
    "SYR_LAW_18_2021": [
        "قانون الاستثمار", "قانون الاستثمار رقم 18 لعام 2021",
        "قانون الاستثمار رقم 18", "قانون 18", "القانون 18",
        "القانون رقم 18", "investment law", "investment law 18",
        "investment law 18/2021", "investment law of 2021",
        "law 18 of 2021", "law 18/2021", "law 18",
    ],
    "SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0": [
        "المرسوم 114", "المرسوم 114 لعام 2025", "المرسوم رقم 114",
        "المرسوم رقم 114 لعام 2025", "تعديل قانون الاستثمار",
        "decree 114", "decree 114 of 2025", "decree 114/2025",
        "investment law amendment", "amendment to the investment law",
    ],
}

output = {
    "sector_keywords": {k: list(v) for k, v in _SECTOR_KEYWORDS.items()},
    "topic_packs": _TOPIC_PACKS,
    "priority_ids": _PRIORITY_IDS,
    "restricted_for_foreigners": _RESTRICTED_FOR_FOREIGNERS,
    "colloquial_law_aliases": COLLOQUIAL_LAW_ALIASES
}

with open("data/thematic/routing_rules.json", "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)

print("Exported to data/thematic/routing_rules.json")
