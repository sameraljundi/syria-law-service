import json
import os

case_law_path = "data/case_law_manifest.json"
translations_path = "data/translations.json"

# 1. Consolidate Case Law (Judgments)
if os.path.exists(case_law_path):
    print("Starting Case Law consolidation...")
    with open(case_law_path, "r", encoding="utf-8") as f:
        case_law = json.load(f)

    translations = {}
    if os.path.exists(translations_path):
        with open(translations_path, "r", encoding="utf-8") as f:
            translations = json.load(f)
        print(f"Loaded {len(translations)} translations from translations.json.")
    else:
        print("Note: translations.json not found. Skipping translation merge (already consolidated).")

    merged_count = 0
    case_list = case_law.get("judgments", []) if isinstance(case_law, dict) else (case_law if isinstance(case_law, list) else [])

    for case in case_list:
        canonical_id = case.get("canonical_id")
        if canonical_id and not case.get("principle_ar"):
            translated_text = translations.get(canonical_id)
            if translated_text:
                case["principle_ar"] = translated_text
                merged_count += 1

    if merged_count > 0:
        tmp_file = case_law_path + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(case_law, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, case_law_path)
        print(f"Integrated {merged_count} translations into case_law_manifest.json.")
    
    if os.path.exists(translations_path):
        try:
            os.remove(translations_path)
            print("Removed redundant translations.json file.")
        except Exception as e:
            print(f"Failed to remove translations.json: {e}")
else:
    print(f"Warning: {case_law_path} not found.")

# 2. Consolidate Legislation (Master Catalog + Ingestion Manifest + Recent Decrees + Article Enrichment)
print("\nStarting Legislation consolidation...")
catalog_path = "data/law_catalog.json"
manifest_path = "data/ingestion_manifest.json"
enrichment_path = "data/article_enrichment.json"
recent_decrees_path = "data/raw/syrian_law_decrees_output/results.json"
master_output_path = "data/legislation_master.json"

if not os.path.exists(catalog_path):
    print(f"Error: Master catalog {catalog_path} not found.")
    exit(1)

with open(catalog_path, "r", encoding="utf-8") as f:
    catalog = json.load(f)

# The catalog holds list under "documents" key
catalog_docs = catalog.get("documents", [])
# Index them by canonical_id
catalog_by_id = {doc["canonical_id"]: doc for doc in catalog_docs if "canonical_id" in doc}
print(f"Loaded {len(catalog_by_id)} documents from law_catalog.json.")

# Load recent 2024-now decrees if available
recent_count = 0
if os.path.exists(recent_decrees_path):
    with open(recent_decrees_path, "r", encoding="utf-8") as f:
        recent_decrees = json.load(f)
    print(f"Loaded {len(recent_decrees)} recent documents from results.json.")
    
    for item in recent_decrees:
        doc_id = item.get("id")
        if not doc_id:
            continue
        
        canonical_id = f"SYR_OFFICIAL_{doc_id}"
        
        # Parse year from date (YYYY-MM-DD)
        date_str = item.get("date")
        year = None
        if date_str and "-" in date_str:
            try:
                year = int(date_str.split("-")[0])
            except ValueError:
                pass
        
        kind = item.get("type", "قرار")
        instrument_type = "Decision"
        if kind == "قانون":
            instrument_type = "Law"
        elif kind == "مرسوم" or kind == "مرسوم تشريعي":
            instrument_type = "Decree"
            
        type_of_text = "Law" if kind == "قانون" else "Regulation, Decree, Ordinance"
        
        # Build master document dictionary for recent decrees
        recent_doc = {
            "canonical_id": canonical_id,
            "title_ar": item.get("title"),
            "title_en": None,
            "year": year,
            "instrument_kind_ar": kind,
            "instrument_type": instrument_type,
            "status": "in_force",
            "validity": "Law Effective",
            "scope": "National",
            "type_of_text": type_of_text,
            "promulgation_date": date_str,
            "adopted_date": date_str,
            "detail_url": item.get("url"),
            "issuer": item.get("issuer"),
            "text_raw": item.get("text"),
            "files": {
                "ar": None,
                "en": None
            },
            "has_pdf": len(item.get("images", [])) > 0,
            "images": item.get("images", [])
        }
        
        catalog_by_id[canonical_id] = recent_doc
        recent_count += 1
else:
    print(f"Warning: Recent decrees file {recent_decrees_path} not found.")

# Load curated manifest if available
manifest_by_id = {}
if os.path.exists(manifest_path):
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    manifest_docs = manifest.get("documents", [])
    manifest_by_id = {doc["canonical_id"]: doc for doc in manifest_docs if "canonical_id" in doc}
    print(f"Loaded {len(manifest_by_id)} curated documents from ingestion_manifest.json.")
else:
    print("Warning: ingestion_manifest.json not found. Curated document descriptions will be skipped.")

# Load article level enrichment if available
article_enrichment = {}
if os.path.exists(enrichment_path):
    with open(enrichment_path, "r", encoding="utf-8") as f:
        article_enrichment = json.load(f)
    print(f"Loaded {len(article_enrichment)} article enrichments from article_enrichment.json.")
else:
    print("Warning: article_enrichment.json not found. Article level data will be skipped.")

# Merge process
curated_merged = 0
articles_nested = 0

# Ensure all curated documents in manifest are present in catalog_by_id
for canonical_id, curated_doc in manifest_by_id.items():
    if canonical_id not in catalog_by_id:
        print(f"Adding curated document {canonical_id} from ingestion_manifest.json that was missing in catalog.")
        catalog_by_id[canonical_id] = {
            "canonical_id": canonical_id,
            "title_ar": curated_doc.get("title_ar"),
            "title_en": curated_doc.get("title_en"),
            "year": curated_doc.get("year"),
            "law_number": curated_doc.get("law_number"),
            "domain": curated_doc.get("domain"),
            "reference": curated_doc.get("reference"),
            "instrument_type": curated_doc.get("instrument_type"),
            "status": curated_doc.get("status", "in_force"),
            "validity": curated_doc.get("validity", "Law Effective"),
            "scope": curated_doc.get("scope", "National"),
            "type_of_text": curated_doc.get("type_of_text"),
            "promulgation_date": curated_doc.get("promulgation_date"),
            "files": curated_doc.get("files", {"ar": None, "en": None})
        }

for canonical_id, doc in catalog_by_id.items():
    # A. Merge curated fields from manifest
    curated_doc = manifest_by_id.get(canonical_id)
    if curated_doc:
        # Merge curated metadata fields
        curated_fields = [
            "title_en", "summary_en", "summary_ar", 
            "domain", "reference",
            "date_of_promulgation", "relevant_provisions", 
            "related_legislation", "historical_context",
            "topics", "thematic_tags", "query_aliases", 
            "keywords", "issue_area", "subtopic",
            "amended_by", "supersedes", "superseded_by", "last_updated"
        ]
        for field in curated_fields:
            if field in curated_doc and curated_doc[field] is not None:
                doc[field] = curated_doc[field]
        
        # Ensure identical paired language fields where possible
        if "title_ar" not in doc or not doc["title_ar"]:
            doc["title_ar"] = curated_doc.get("title_ar")
        if "summary_ar" not in doc or not doc["summary_ar"]:
            doc["summary_ar"] = curated_doc.get("summary_ar")
            
        curated_merged += 1

    # B. Initialize empty articles dict
    doc["articles"] = {}

# Nest article level details
for chunk_id, enrich in article_enrichment.items():
    doc_id = enrich.get("document_id")
    art_num = enrich.get("article_number")
    
    if doc_id and art_num:
        doc = catalog_by_id.get(doc_id)
        if doc:
            # Map values with identical Arabic / English placeholders
            doc["articles"][str(art_num)] = {
                "article_domain": enrich.get("article_domain"),
                "article_sub_domain": enrich.get("article_sub_domain"),
                "colloquial_law_name": enrich.get("colloquial_law_name"),
                "keywords_ar": enrich.get("keywords", []),
                "keywords_en": None,  # English placeholder
                "article_summary_ar": enrich.get("article_summary"),
                "article_summary_en": None  # English placeholder
            }
            articles_nested += 1

# Build the final output structure
master_output = {
    "_schema": {
        "description": "Unified Master Legislation Database consolidating law catalog metadata, curated descriptions, recent 2024-now decrees, and article-level enrichments.",
        "generated_at": catalog.get("_schema", {}).get("generated_at"),
        "paired_language_metadata": True,
        "stats": {
            "total_historical_documents": len(catalog_docs),
            "total_recent_documents_added": recent_count,
            "total_documents": len(catalog_by_id),
            "documents_with_curated_metadata": curated_merged,
            "total_articles_nested": articles_nested
        }
    },
    "documents": catalog_by_id
}

# Write to file
tmp_master = master_output_path + ".tmp"
with open(tmp_master, "w", encoding="utf-8") as f:
    json.dump(master_output, f, ensure_ascii=False, indent=2)
os.replace(tmp_master, master_output_path)

print(f"Legislation Master database created successfully at {master_output_path}!")
print(f"  - Added {recent_count} recent 2024-now documents.")
print(f"  - Merged curated descriptions for {curated_merged} documents.")
print(f"  - Nested {articles_nested} articles into their respective laws.")
