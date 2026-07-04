#!/usr/bin/env python3
"""Merge human or external-model Arabic translations into case_law_manifest.json.

Accepts JSON (list or dict keyed by canonical_id) or CSV (canonical_id, principle_ar).

Usage:
  python scripts/merge_case_principle_ar.py translations.json
  python scripts/merge_case_principle_ar.py translations.csv
  python scripts/merge_case_principle_ar.py --tier official translations.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data" / "case_law_manifest.json"


def _load_translations(path: Path) -> dict[str, str]:
    if path.suffix.lower() == ".csv":
        out: dict[str, str] = {}
        with path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise ValueError("CSV has no header row")
            fields = {h.strip().lower(): h for h in reader.fieldnames}
            cid_key = fields.get("canonical_id") or fields.get("id")
            ar_key = fields.get("principle_ar") or fields.get("arabic") or fields.get("text_arabic")
            if not cid_key or not ar_key:
                raise ValueError("CSV needs columns: canonical_id, principle_ar")
            for row in reader:
                cid = (row.get(cid_key) or "").strip()
                ar = (row.get(ar_key) or "").strip()
                if cid and ar:
                    out[cid] = ar
        return out

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        if "judgments" in data:
            return {
                (j.get("canonical_id") or "").strip(): (j.get("principle_ar") or "").strip()
                for j in data["judgments"]
                if (j.get("canonical_id") or "").strip() and (j.get("principle_ar") or "").strip()
            }
        return {k.strip(): v.strip() for k, v in data.items() if k.strip() and str(v).strip()}

    if isinstance(data, list):
        out = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            cid = (item.get("canonical_id") or item.get("id") or "").strip()
            ar = (item.get("principle_ar") or item.get("arabic") or "").strip()
            if cid and ar:
                out[cid] = ar
        return out

    raise ValueError("Unsupported JSON shape — use list, dict, or judgments[] export")


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge principle_ar into case law manifest")
    parser.add_argument("translations", type=Path, help="JSON or CSV with Arabic principles")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument(
        "--tier",
        default="machine",
        choices=("official", "machine", "human"),
        help="translation_tier stored on merged judgments (default: machine)",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.translations.exists():
        print(f"Not found: {args.translations}", file=sys.stderr)
        return 1
    if not args.manifest.exists():
        print(f"Not found: {args.manifest}", file=sys.stderr)
        return 1

    incoming = _load_translations(args.translations)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    judgments = manifest.get("judgments") or []
    by_id = {j.get("canonical_id"): j for j in judgments if j.get("canonical_id")}

    merged = 0
    missing: list[str] = []
    for cid, ar in incoming.items():
        if cid not in by_id:
            missing.append(cid)
            continue
        by_id[cid]["principle_ar"] = ar
        by_id[cid]["translation_tier"] = args.tier
        merged += 1

    total_ar = sum(1 for j in judgments if (j.get("principle_ar") or "").strip())
    print(f">>> Incoming: {len(incoming)} translation(s)")
    print(f">>> Merged: {merged}")
    print(f">>> Manifest total with principle_ar: {total_ar} / {len(judgments)}")
    if missing:
        print(f">>> Unknown canonical_id(s): {len(missing)}")
        for cid in missing[:10]:
            print(f"    {cid}")
        if len(missing) > 10:
            print("    ...")

    if args.dry_run:
        print(">>> Dry run — manifest not written.")
        return 0

    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f">>> Wrote {args.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
