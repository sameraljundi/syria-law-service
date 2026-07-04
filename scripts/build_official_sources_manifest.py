#!/usr/bin/env python3
"""Build normalized manifests from Syrian Memory official source exports.

Inputs:
  data/raw/syrian_gazette/results.json + images/*.pdf
  data/raw/syrian_law_decrees_output/results.json + images/*

Outputs:
  data/official_sources/gazette_manifest.json
  data/official_sources/decrees_manifest.json
  data/official_sources/build_report.json

Usage:
  python scripts/build_official_sources_manifest.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAZETTE_JSON = ROOT / "data/raw/syrian_gazette/results.json"
DECREES_JSON = ROOT / "data/raw/syrian_law_decrees_output/results.json"
OUT_DIR = ROOT / "data/official_sources"
CATALOG_PATH = ROOT / "data/law_catalog.json"

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _load_catalog_index(catalog_path: Path) -> dict:
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    by_ref: dict[tuple[str, int], list[str]] = {}
    for doc in data.get("documents", []):
        num = str(doc.get("law_number") or "").strip().translate(_DIGIT_MAP)
        year = doc.get("year")
        cid = doc.get("canonical_id")
        if num and year and cid:
            by_ref.setdefault((num, int(year)), []).append(cid)
    return by_ref


def _resolve_image_paths(images: list[str], base_dir: Path) -> list[str]:
    out: list[str] = []
    for img in images or []:
        name = Path(img).name
        local = base_dir / "images" / name
        if local.exists():
            out.append(str(local.relative_to(ROOT)))
    return out


def _extract_instrument_ref(title: str, text: str) -> tuple[str | None, int | None]:
    blob = f"{title}\n{text}".translate(_DIGIT_MAP)
    patterns = [
        r"المرسوم(?:\s+التشريعي)?\s+رقم\s*[\(/]?(\d+)\s*[\)/]?\s*(?:لعام\s*)?(\d{4})",
        r"القانون\s+رقم\s*[\(/]?(\d+)\s*[\)/]?\s*(?:لعام\s*)?(\d{4})",
        r"القرار\s+رقم\s*[\(/]?(\d+)\s*[\)/]?\s*(?:ل(?:عام|سنة)?\s*)?(\d{4})?",
        r"مرسوم\s+رقم\s*[\(/]?(\d+)\s*[\)/]?\s*(?:لعام\s*)?(\d{4})",
    ]
    for pat in patterns:
        m = re.search(pat, blob, re.I | re.M)
        if m:
            num = m.group(1)
            year = m.group(2)
            if year:
                return num, int(year)
            ym = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", blob)
            if ym:
                return num, int(ym.group(1))
    ym = re.search(r"(\d{4})[-/](\d{2})[-/](\d{2})", blob)
    if ym:
        return None, int(ym.group(1))
    return None, None


def _link_catalog(by_ref: dict, num: str | None, year: int | None) -> str | None:
    if not num or not year:
        return None
    num = str(int(num)) if num.isdigit() else num
    matches = by_ref.get((num, year), [])
    return matches[0] if len(matches) == 1 else None


def _build_decrees(by_ref: dict) -> tuple[list[dict], dict]:
    rows = json.loads(DECREES_JSON.read_text(encoding="utf-8"))
    base = DECREES_JSON.parent
    out: list[dict] = []
    linked = 0
    for row in rows:
        sid = row["id"]
        title = row.get("title") or ""
        text = (row.get("text") or "").strip()
        num, year = _extract_instrument_ref(title, text)
        files = _resolve_image_paths(row.get("images"), base)
        entry = {
            "canonical_id": f"SYR_OFFICIAL_{sid}",
            "source_id": sid,
            "source_collection": "syrian_law_decrees",
            "document_type": "official_instrument",
            "title_ar": title,
            "instrument_type": row.get("type") or "",
            "issuer": row.get("issuer") or "",
            "promulgation_date": row.get("date") or "",
            "law_number": num,
            "year": year,
            "text_arabic": text,
            "source_url": row.get("url") or "",
            "files": {"images": files},
            "status": "in_force",
            "domain": "administrative",
        }
        cat = _link_catalog(by_ref, num, year)
        if cat:
            entry["linked_catalog_id"] = cat
            linked += 1
        out.append(entry)
    stats = {"total": len(out), "with_text": sum(1 for e in out if e["text_arabic"]), "catalog_linked": linked}
    return out, stats


def _build_gazette(by_ref: dict) -> tuple[list[dict], dict]:
    rows = json.loads(GAZETTE_JSON.read_text(encoding="utf-8"))
    base = GAZETTE_JSON.parent
    out: list[dict] = []
    for row in rows:
        sid = row["id"]
        title = row.get("title") or ""
        text = (row.get("text") or "").strip()
        files = _resolve_image_paths(row.get("images"), base)
        pdfs = [f for f in files if f.endswith(".pdf")]
        entry = {
            "canonical_id": f"SYR_GAZETTE_{sid}",
            "source_id": sid,
            "source_collection": "syrian_gazette",
            "document_type": "official_gazette",
            "title_ar": title,
            "instrument_type": row.get("type") or "الجريدة الرسمية",
            "issuer": row.get("issuer") or "",
            "promulgation_date": row.get("date") or "",
            "text_arabic": text,
            "source_url": row.get("url") or "",
            "files": {"pdf": pdfs[0] if pdfs else None, "images": files},
            "status": "in_force",
            "domain": "administrative",
        }
        out.append(entry)
    stats = {
        "total": len(out),
        "with_index_text": sum(1 for e in out if e["text_arabic"]),
        "with_pdf": sum(1 for e in out if e["files"].get("pdf")),
    }
    return out, stats


def main() -> int:
    if not GAZETTE_JSON.exists() or not DECREES_JSON.exists():
        print("Missing results.json in gazette or decrees directory", file=sys.stderr)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    by_ref = _load_catalog_index(CATALOG_PATH) if CATALOG_PATH.exists() else {}

    decrees, dec_stats = _build_decrees(by_ref)
    gazette, gaz_stats = _build_gazette(by_ref)

    (OUT_DIR / "decrees_manifest.json").write_text(
        json.dumps({"_schema": {"source": str(DECREES_JSON.relative_to(ROOT)), **dec_stats}, "documents": decrees},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (OUT_DIR / "gazette_manifest.json").write_text(
        json.dumps({"_schema": {"source": str(GAZETTE_JSON.relative_to(ROOT)), **gaz_stats}, "documents": gazette},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    report = {
        "decrees": dec_stats,
        "gazette": gaz_stats,
        "decree_types": Counter(d["instrument_type"] for d in decrees),
        "decree_years": Counter((d.get("promulgation_date") or "")[:4] for d in decrees),
    }
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=dict) + "\n", encoding="utf-8")

    print(f">>> Decrees: {dec_stats['total']} ({dec_stats['with_text']} with text, {dec_stats['catalog_linked']} linked to catalog)")
    print(f">>> Gazette: {gaz_stats['total']} ({gaz_stats['with_index_text']} with index text, {gaz_stats['with_pdf']} with PDF)")
    print(f">>> Wrote manifests to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
