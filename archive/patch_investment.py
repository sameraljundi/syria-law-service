import json

with open("data/thematic/investment_laws.json", "r", encoding="utf-8") as f:
    data = json.load(f)

new_entry = {
    "canonical_id": "SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0",
    "subtopic": "Investment Law Amendment",
    "thematic_tags": ["investment_laws", "investment"],
    "summary_en": "Decree 114 of 2025: Amendment to the Investment Law",
    "query_aliases": [
        "Decree 114/2025",
        "Decree 114",
        "Investment Law Amendment",
        "المرسوم 114",
        "المرسوم 114 لعام 2025",
        "تعديل قانون الاستثمار"
    ],
    "syria_law_topic": "Investment Laws",
    "syria_law_source": "data/syria_law/legislation/Investment Laws | SYRIA.LAW.pdf",
    "summary_ar": "المرسوم 114 لعام 2025: تعديل قانون الاستثمار",
    "related_canonical_ids": ["SYR_LAW_18_2021", "SYR_DECREE_114_2025"]
}

# Avoid duplicate
if not any(e["canonical_id"] == "SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0" for e in data["entries"]):
    data["entries"].append(new_entry)

with open("data/thematic/investment_laws.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
