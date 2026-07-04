import json

with open("data/thematic/investment_laws.json", "r", encoding="utf-8") as f:
    data = json.load(f)

new_entry = {
    "canonical_id": "SYR_OFFICIAL_687b87ee391144f92b863ccb",
    "subtopic": "Industrial Cities Investment System",
    "thematic_tags": ["investment_laws", "investment"],
    "summary_en": "Decision on the Investment System in Industrial Cities",
    "query_aliases": [
        "Industrial Cities Investment System",
        "قرار نظام الاستثمار في المدن الصناعية"
    ],
    "syria_law_topic": "Investment Laws",
    "syria_law_source": "data/syria_law/legislation/Investment Laws | SYRIA.LAW.pdf",
    "summary_ar": "قرار نظام الاستثمار في المدن الصناعية"
}

if not any(e["canonical_id"] == "SYR_OFFICIAL_687b87ee391144f92b863ccb" for e in data["entries"]):
    data["entries"].append(new_entry)

with open("data/thematic/investment_laws.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
