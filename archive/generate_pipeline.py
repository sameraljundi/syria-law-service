import os
import re

def extract_body(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    
    # We want to remove imports and just keep the functions
    content = re.sub(r"^import .*\n", "", content, flags=re.MULTILINE)
    content = re.sub(r"^from .*\n", "", content, flags=re.MULTILINE)
    content = re.sub(r"if __name__ == .*:[\s\S]*", "", content)
    return content.strip()

case_law = extract_body("ingestion/case_law_ingest.py")
official_sources = extract_body("ingestion/official_sources_ingest.py")
sector_guides = extract_body("ingestion/ingest_sector_guides.py")
incremental = extract_body("ingestion/incremental_decree_ingest.py")

with open("ingestion/pipeline.py", "w", encoding="utf-8") as f:
    f.write("""import argparse
import json
import os
import re
import uuid
import shutil
from pathlib import Path
import subprocess

from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue, PointStruct
from etl_pipeline import COLLECTION_NAME, get_model, qdrant

# --- CASE LAW ---
""")
    f.write(case_law)
    f.write("\n\n# --- OFFICIAL SOURCES ---\n")
    f.write(official_sources)
    f.write("\n\n# --- SECTOR GUIDES ---\n")
    f.write(sector_guides)
    f.write("\n\n# --- INCREMENTAL DECREES ---\n")
    f.write(incremental)
    
    f.write("""

def main():
    parser = argparse.ArgumentParser(description="Unified Ingestion Pipeline")
    parser.add_argument("--type", choices=["case_law", "official_sources", "sector_guides", "incremental"], required=True)
    parser.add_argument("--path", default="", help="Path to JSON file to ingest")
    args = parser.parse_args()

    if args.type == "case_law":
        path = args.path or DEFAULT_CASE_LAW_MANIFEST
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        ingest_case_law(data)
    elif args.type == "official_sources":
        path = args.path or DEFAULT_OFFICIAL_MANIFEST
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        ingest_official_sources(data)
    elif args.type == "sector_guides":
        path = args.path or "data/syria_law/legislation/sector_guides"
        ingest_sector_guides(path)
    elif args.type == "incremental":
        process_incoming_decrees()

if __name__ == "__main__":
    main()
""")

print("Generated ingestion/pipeline.py")
