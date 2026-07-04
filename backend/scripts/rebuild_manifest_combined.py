import json
import os
import uuid
import re

manifest_path = "data/official_sources/decrees_manifest.json"
results_path = "data/raw/syrian_memory_2026/results.json"
parliament_dir = "data/raw/Syria_law_Parlimant_1920-2024_ar"

manifest = {
    "_meta": {
        "collection": "combined_decrees_and_parliament",
        "last_updated": "2026-06-25"
    },
    "documents": {}
}

# 1. Process syrian_memory_2026
try:
    with open(results_path, "r", encoding="utf-8") as f:
        results_data = json.load(f)
    
    for doc in results_data:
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
        
        year = None
        if doc.get("date") and len(doc["date"]) >= 4:
            try:
                year = int(doc["date"][:4])
            except ValueError:
                pass
        if year:
            meta["year"] = year

        manifest["documents"][canonical_id] = meta
    print(f"Loaded {len(results_data)} from syrian_memory_2026")
except Exception as e:
    print(f"Failed to read syrian_memory_2026: {e}")

# 2. Process Parliament PDFs
parliament_count = 0
for root, dirs, files in os.walk(parliament_dir):
    for filename in files:
        if filename.endswith(".pdf") and not filename.startswith("._"):
            # Folder name is usually the year
            year_str = os.path.basename(root)
            year = int(year_str) if year_str.isdigit() else None
            
            # File name is usually like "23828_مرسوم كذا كذا.pdf"
            title_ar = filename.replace(".pdf", "")
            title_ar = re.sub(r"^\d+_", "", title_ar)
            
            # Generate stable ID from filename
            doc_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, filename))
            canonical_id = f"SYR_OFFICIAL_{doc_uuid}"
            
            # Relative path from project root
            rel_path = os.path.join(os.path.relpath(root, start="."), filename)
            
            meta = {
                "canonical_id": canonical_id,
                "title_ar": title_ar,
                "document_type": "official_instrument",
                "instrument_type": "Law/Decree",
                "files": {"ar": rel_path, "en": None}
            }
            if year:
                meta["year"] = year
            
            manifest["documents"][canonical_id] = meta
            parliament_count += 1

print(f"Loaded {parliament_count} from Parliament PDFs")

with open(manifest_path, "w", encoding="utf-8") as f:
    json.dump(manifest, f, ensure_ascii=False, indent=2)

print(f"Successfully rebuilt manifest with {len(manifest['documents'])} total documents.")
