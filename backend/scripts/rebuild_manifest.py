import json

results_path = "data/raw/syrian_memory_2026/results.json"
manifest_path = "data/official_sources/decrees_manifest.json"

with open(results_path, "r", encoding="utf-8") as f:
    results_data = json.load(f)

manifest = {
    "_meta": {
        "collection": "syrian_law_decrees_2024_2026",
        "last_updated": "2026-06-25"
    },
    "documents": {}
}

for doc in results_data:
    # Build a metadata object similar to what etl_pipeline expects
    canonical_id = f"SYR_OFFICIAL_{doc['id']}"
    
    meta = {
        "canonical_id": canonical_id,
        "title_ar": doc.get("title", ""),
        "date_of_promulgation": doc.get("date", ""),
        "document_type": "official_instrument",
        "instrument_type": doc.get("type", "Decree"),
        "issuer": doc.get("issuer", ""),
        "text_raw": doc.get("text", ""),
        "images": doc.get("images", []),
        "files": {"ar": None, "en": None}
    }
    
    # Try to extract year
    year = None
    if doc.get("date") and len(doc["date"]) >= 4:
        try:
            year = int(doc["date"][:4])
        except ValueError:
            pass
    if year:
        meta["year"] = year

    manifest["documents"][canonical_id] = meta

with open(manifest_path, "w", encoding="utf-8") as f:
    json.dump(manifest, f, ensure_ascii=False, indent=2)

print(f"Rebuilt decrees_manifest.json with {len(manifest['documents'])} documents.")
