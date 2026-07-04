import json
import os

manifest_path = "data/official_sources/decrees_manifest.json"
results_path = "data/raw/syrian_law_decrees_2024_2026/results.json"

with open(manifest_path, "r", encoding="utf-8") as f:
    manifest_data = json.load(f)

with open(results_path, "r", encoding="utf-8") as f:
    results_data = json.load(f)

merged = 0
for doc_meta in results_data:
    doc_id = doc_meta["canonical_id"]
    if doc_id not in manifest_data:
        doc_meta["document_type"] = "official_instrument"
        manifest_data[doc_id] = doc_meta
        merged += 1

with open(manifest_path, "w", encoding="utf-8") as f:
    json.dump(manifest_data, f, ensure_ascii=False, indent=2)

print(f"Merged {merged} new items into decrees_manifest.json")
