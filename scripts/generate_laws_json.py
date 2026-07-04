import json
import os

master_path = "data/legislation_master.json"
output_path = "data/laws.json"

if not os.path.exists(master_path):
    print(f"Error: {master_path} not found.")
    exit(1)

print("Loading legislation master database...")
with open(master_path, "r", encoding="utf-8") as f:
    master = json.load(f)

documents = master.get("documents", {})
print(f"Loaded {len(documents)} documents.")

# Sort documents chronologically by year and canonical_id
sorted_docs = sorted(
    documents.values(),
    key=lambda x: (x.get("year") or 0, x.get("canonical_id") or "")
)

final_output = []
for idx, doc in enumerate(sorted_docs, 1):
    seq_id = f"law{idx:03d}"
    title_ar = doc.get("title_ar") or ""
    title_en = doc.get("title_en")
    
    final_output.append({
        "id": seq_id,
        "name": title_ar,
        "name_en": title_en if title_en else None,
        "name_ar": title_ar,
        "url": f"https://syrianmemory.org/archive/laws/{seq_id}",
        "canonical_id": doc.get("canonical_id"),
        "original_url": doc.get("detail_url")
    })

print(f"Writing final short laws dataset to {output_path}...")
with open(output_path, "w", encoding="utf-8") as f:
    json.dump(final_output, f, ensure_ascii=False, indent=2)

print(f"Done! Successfully generated laws.json with {len(final_output)} laws.")
