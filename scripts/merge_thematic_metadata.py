#!/usr/bin/env python3
"""Merge incremental thematic metadata into data/ingestion_manifest.json.

Add one JSON file per topic under data/thematic/ (e.g. hlp.json, labor.json).
Re-run any time you add entries — safe to run repeatedly.

Each file shape:
  {
    "_meta": { "issue_area": "HLP", "query_aliases": [...] },
    "entries": [
      {
        "canonical_id": "SYR_LAW_10_2018",          // preferred
        "law_number": "10", "year": 2018,          // or resolve from catalog
        "subtopic": "...",
        "thematic_tags": ["hlp", "housing"],
        "summary_en": "...",
        "summary_ar": "...",
        "query_aliases": ["..."],
        "related_canonical_ids": ["..."]
      }
    ]
  }

Usage:
  python scripts/merge_thematic_metadata.py
  python scripts/merge_thematic_metadata.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEMATIC_DIR = ROOT / "data" / "thematic"
MANIFEST_PATH = ROOT / "data" / "ingestion_manifest.json"
CATALOG_PATH = ROOT / "data" / "law_catalog.json"

_LIST_FIELDS = ("thematic_tags", "query_aliases", "related_canonical_ids", "topics", "keywords")
_SCALAR_FIELDS = ("issue_area", "subtopic", "summary_en", "summary_ar", "domain")


def _load_catalog_index(catalog_path: Path) -> dict[str, dict]:
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    by_id = {d["canonical_id"]: d for d in data.get("documents", []) if d.get("canonical_id")}
    by_ref: dict[tuple[str, int], list[str]] = {}
    for d in data.get("documents", []):
        num = str(d.get("law_number") or "").strip()
        year = d.get("year")
        cid = d.get("canonical_id")
        if num and year and cid:
            by_ref.setdefault((num, int(year)), []).append(cid)
    return {"by_id": by_id, "by_ref": by_ref}


def _resolve_canonical_id(entry: dict, catalog: dict) -> str | None:
    if entry.get("canonical_id"):
        return entry["canonical_id"]
    num = str(entry.get("law_number") or "").strip()
    year = entry.get("year")
    if not num or not year:
        return None
    matches = catalog["by_ref"].get((num, int(year)), [])
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        print(f"    WARN ambiguous {num}/{year}: {matches[:3]}", file=sys.stderr)
    return None


def _union_list(existing: list | None, new: list | None) -> list:
    out = list(existing or [])
    for item in new or []:
        if item and item not in out:
            out.append(item)
    return out


def _merge_entry(doc: dict, entry: dict, issue_area: str) -> None:
    if issue_area:
        doc["issue_area"] = issue_area
    for key in _SCALAR_FIELDS:
        val = entry.get(key)
        if val is not None and str(val).strip():
            doc[key] = val
    for key in _LIST_FIELDS:
        if entry.get(key):
            doc[key] = _union_list(doc.get(key), entry[key])
    if entry.get("summary_en") and not doc.get("relevant_provisions"):
        doc["relevant_provisions"] = entry["summary_en"]
    tags = entry.get("thematic_tags") or []
    if tags:
        doc["topics"] = _union_list(doc.get("topics"), tags)


def _catalog_stub(catalog_doc: dict) -> dict:
    return {
        "canonical_id": catalog_doc["canonical_id"],
        "title_ar": catalog_doc.get("title_ar", ""),
        "law_number": catalog_doc.get("law_number", ""),
        "year": catalog_doc.get("year"),
        "status": catalog_doc.get("status", "in_force"),
        "files": catalog_doc.get("files") or {},
        "parliament_nid": catalog_doc.get("parliament_nid"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge thematic JSON files into ingestion manifest")
    parser.add_argument("--thematic-dir", type=Path, default=THEMATIC_DIR)
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    parser.add_argument("--catalog", type=Path, default=CATALOG_PATH)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.thematic_dir.is_dir():
        print(f"Thematic dir not found: {args.thematic_dir}", file=sys.stderr)
        return 1

    catalog = _load_catalog_index(args.catalog) if args.catalog.exists() else {"by_id": {}, "by_ref": {}}
    manifest = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest.exists() else {"documents": []}
    docs = manifest.setdefault("documents", [])
    by_id = {d["canonical_id"]: d for d in docs if d.get("canonical_id")}

    files = sorted(p for p in args.thematic_dir.glob("*.json") if not p.name.startswith("_"))
    if not files:
        print(f"No thematic JSON files in {args.thematic_dir}")
        return 0

    merged = 0
    skipped = 0
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("_meta") or {}
        issue_area = meta.get("issue_area", path.stem.upper())
        entries = data.get("entries") or []
        print(f">>> {path.name}: {len(entries)} entry/entries ({issue_area})")
        for entry in entries:
            cid = _resolve_canonical_id(entry, catalog)
            if not cid:
                skipped += 1
                print(f"    SKIP unresolved: {entry}", file=sys.stderr)
                continue
            if cid not in by_id:
                cat = catalog["by_id"].get(cid)
                if not cat:
                    skipped += 1
                    print(f"    SKIP not in catalog: {cid}", file=sys.stderr)
                    continue
                by_id[cid] = _catalog_stub(cat)
                docs.append(by_id[cid])
            _merge_entry(by_id[cid], entry, issue_area)
            merged += 1

    print(f">>> Merged {merged} document(s), skipped {skipped}")
    print(f">>> Manifest now has {len(docs)} document(s)")

    if args.dry_run:
        print(">>> Dry run — manifest not written.")
        return 0

    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f">>> Wrote {args.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
