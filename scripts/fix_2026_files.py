#!/usr/bin/env python3
"""
scripts/fix_2026_files.py

Adds empty "files": {} to any manifest entry that is missing it.
The 80 × 2026 parliament entries have no PDF — they were scraped as text-only.
The ETL validator requires the field to exist (even if empty).

Safe to run repeatedly — idempotent.

    python3 scripts/fix_2026_files.py           # dry-run
    python3 scripts/fix_2026_files.py --write   # apply in-place
"""
from __future__ import annotations
import json, re, sys, shutil
from pathlib import Path

MASTER = Path("data/legislation_master.json")
BACKUP = Path("data/legislation_master.files_backup.json")
WRITE  = "--write" in sys.argv

HEX_RE = re.compile(r"^[0-9a-f]{24}$")  # MongoDB ObjectId

with open(MASTER, encoding="utf-8") as f:
    master = json.load(f)

is_list  = isinstance(master, list)
root_key = next((k for k in ("documents","laws","items")
                 if isinstance(master, dict) and k in master), None)
docs = master if is_list else (master[root_key] if root_key else [])
if isinstance(docs, dict): docs = list(docs.values())
print(f"✓ Loaded {len(docs)} documents")

missing_files  = 0
hex_id_count   = 0
fixed          = 0

for doc in docs:
    cid = str(doc.get("canonical_id",""))
    is_hex = bool(HEX_RE.match(cid))
    if is_hex:
        hex_id_count += 1

    # Fix 1: missing "files" field
    if "files" not in doc:
        doc["files"] = {}
        missing_files += 1
        fixed += 1

    # Fix 2: "files" is None
    elif doc["files"] is None:
        doc["files"] = {}
        fixed += 1

    # Fix 3: inline text present but no file entry — add a synthetic text entry
    # so the ETL knows to use _inline_text_ar rather than looking for a PDF
    if doc.get("_inline_text_ar") and not doc["files"]:
        doc["files"] = {"text_ar": {"type": "inline", "source": "_inline_text_ar"}}
        fixed += 1  # already counted above if files was missing

print(f"\n📊 Missing 'files' fields added: {missing_files}")
print(f"   Hex-ID entries (2026):       {hex_id_count}")
print(f"   Total fixes applied:         {fixed}")

if WRITE:
    shutil.copy(MASTER, BACKUP)
    print(f"\n✓ Backup → {BACKUP}")
    out = docs if is_list else {**master, (root_key or "documents"): docs}
    with open(MASTER, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"✓ Written → {MASTER}")
    print(f"\nNow run:")
    print(f"  docker compose --profile ingest run --rm ingestion \\")
    print(f"    python /app/ingestion/etl_pipeline.py \\")
    print(f"    --manifest /app/data/legislation_master.json --incremental")
else:
    print(f"\n⚠  DRY RUN — add --write to apply")
