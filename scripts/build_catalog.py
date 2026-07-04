#!/usr/bin/env python3
"""Build data/law_catalog.json from parliament_laws_all.csv + data/raw/Syria_law_Parlimant_1920-2024_ar/."""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "data" / "parliament_laws_all.csv"
PDF_ROOT = ROOT / "data" / "raw" / "pdf"
MANIFEST_PATH = ROOT / "data" / "ingestion_manifest.json"
CATALOG_PATH = ROOT / "data" / "law_catalog.json"

KIND_PREFIX = {
    "قانون": "LAW",
    "مرسوم تشريعي": "DECREE",
    "مرسوم": "DECREE",
    "قرار": "DECISION",
    "مرسوم اشتراعي": "PARLIAMENTARY_DECREE",
    "قرار بقانون": "LAW_BY_DECREE",
    "قرار جمهوري": "REPUBLIC_DECISION",
}

KIND_EN = {
    "قانون": "Law",
    "مرسوم تشريعي": "Legislative Decree",
    "مرسوم": "Decree",
    "قرار": "Decision",
    "مرسوم اشتراعi": "Parliamentary Decree",
    "مرسوم اشتراعي": "Parliamentary Decree",
    "قرار بقانون": "Law by Decree",
    "قرار جمهورi": "Republican Decision",
    "قرار جمهوري": "Republican Decision",
}

STATUS_MAP = {
    "نافذ": "in_force",
    "غير نافذ": "repealed",
}

VALIDITY_MAP = {
    "in_force": "Law Effective",
    "repealed": "Law Unenforced",
    "amended": "Law Modified",
    "draft": "Warning",
}

TYPE_OF_TEXT = {
    "Law": "Law",
    "Legislative Decree": "Regulation, Decree, Ordinance",
    "Decree": "Regulation, Decree, Ordinance",
    "Decision": "Regulation, Decree, Ordinance",
    "Parliamentary Decree": "Regulation, Decree, Ordinance",
    "Law by Decree": "Law",
    "Republican Decision": "Regulation, Decree, Ordinance",
}


def _year_from_row(row: dict) -> int | None:
    date = (row.get("date") or "").strip()
    if len(date) >= 4 and date[:4].isdigit():
        return int(date[:4])
    src = (row.get("source_year") or "").strip()
    if src.isdigit():
        return int(src)
    return None


def _normalize_num(num: str) -> str:
    num = (num or "").strip()
    if not num or num == "0":
        return "0"
    # Strip leading zeros but keep non-numeric as-is
    if num.isdigit():
        return str(int(num))
    return num


def _ascii_slug(text: str, max_len: int = 24) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").upper()
    return text[:max_len] or "DOC"


def _proposed_canonical_id(row: dict) -> str:
    kind = row.get("kind", "")
    prefix = KIND_PREFIX.get(kind, "INSTR")
    num = _normalize_num(row.get("num", ""))
    year = _year_from_row(row)
    year_part = str(year) if year else "0000"
    return f"SYR_{prefix}_{num}_{year_part}"


def _index_pdfs() -> dict[str, Path]:
    by_nid: dict[str, Path] = {}
    for pdf in PDF_ROOT.rglob("*.pdf"):
        stem = pdf.stem
        if "_" not in stem:
            continue
        nid, _ = stem.split("_", 1)
        if nid.isdigit():
            by_nid[nid] = pdf
    return by_nid


def _load_manifest_index() -> dict[tuple[str, str, int], list[str]]:
    """Map (kind_en, law_number, year) -> existing canonical_ids from curated manifest."""
    if not MANIFEST_PATH.exists():
        return {}
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    index: dict[tuple[str, str, int], list[str]] = defaultdict(list)
    for doc in data.get("documents", []):
        year = doc.get("year")
        num = _normalize_num(str(doc.get("law_number", "")))
        if year is None:
            continue
        inst = doc.get("instrument_type") or ""
        if inst:
            index[(inst, num, int(year))].append(doc["canonical_id"])
        # Also index by canonical prefix
        cid = doc.get("canonical_id", "")
        if cid.startswith("SYR_LAW_"):
            index[("Law", num, int(year))].append(cid)
        elif cid.startswith("SYR_DECREE_"):
            index[("Legislative Decree", num, int(year))].append(cid)
    return index


def _pick_canonical_id(row: dict, manifest_index: dict, used: set[str]) -> str:
    kind = row.get("kind", "")
    kind_en = KIND_EN.get(kind, kind)
    num = _normalize_num(row.get("num", ""))
    year = _year_from_row(row)
    nid = row.get("nid", "")

    if year is not None:
        candidates = manifest_index.get((kind_en, num, year), [])
        for cid in candidates:
            if cid not in used:
                return cid

    base = _proposed_canonical_id(row)
    if base not in used:
        return base

    # Disambiguate duplicates (same kind/num/year) with parliament nid
    disambig = f"{base}_N{nid}"
    if disambig not in used:
        return disambig

    suffix = 2
    while f"{disambig}_{suffix}" in used:
        suffix += 1
    return f"{disambig}_{suffix}"


def build_catalog() -> dict:
    pdfs = _index_pdfs()
    manifest_index = _load_manifest_index()
    used_ids: set[str] = set()

    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    entries = []
    stats = Counter()

    for row in rows:
        nid = row.get("nid", "").strip()
        year = _year_from_row(row)
        kind = row.get("kind", "").strip()
        kind_en = KIND_EN.get(kind, kind)
        status_ar = row.get("status", "").strip()
        status = STATUS_MAP.get(status_ar, "in_force")
        pdf_path = pdfs.get(nid)
        canonical_id = _pick_canonical_id(row, manifest_index, used_ids)
        used_ids.add(canonical_id)

        promulgation_date = (row.get("date") or "").strip() or None
        instrument_type = kind_en
        type_of_text = TYPE_OF_TEXT.get(kind_en, "Law")

        entry = {
            "canonical_id": canonical_id,
            "parliament_nid": int(nid) if nid.isdigit() else nid,
            "law_number": _normalize_num(row.get("num", "")),
            "year": year,
            "instrument_kind_ar": kind,
            "instrument_type": instrument_type,
            "title_ar": (row.get("title") or "").strip(),
            "status": status,
            "validity": VALIDITY_MAP.get(status, "Law Effective"),
            "scope": "National",
            "type_of_text": type_of_text,
            "promulgation_date": promulgation_date,
            "adopted_date": promulgation_date,
            "detail_url": (row.get("detail_url") or "").strip() or None,
            "source_year_bucket": row.get("source_year"),
            "files": {
                "ar": str(pdf_path.relative_to(ROOT)) if pdf_path else None,
                "en": None,
            },
            "has_pdf": pdf_path is not None,
        }
        entries.append(entry)
        stats["total"] += 1
        stats[f"status:{status}"] += 1
        stats[f"kind:{kind}"] += 1
        if pdf_path:
            stats["with_pdf"] += 1
        else:
            stats["missing_pdf"] += 1

    entries.sort(key=lambda e: (e.get("year") or 0, e["canonical_id"]))

    return {
        "_schema": {
            "_doc": "Auto-generated master register from parliament.gov.sy CSV + local PDF archive.",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources": {
                "csv": str(CSV_PATH.relative_to(ROOT)),
                "pdf_root": str(PDF_ROOT.relative_to(ROOT)),
            },
            "stats": dict(stats),
            "primary_key": "parliament_nid",
            "notes": [
                "canonical_id is stable where possible; duplicates append _N{nid}.",
                "Merge with data/ingestion_manifest.json for SYRIA.LAW enrichment.",
                "PDF path is the full relative path including .pdf extension.",
            ],
        },
        "documents": entries,
    }


def main():
    if not CSV_PATH.exists():
        raise SystemExit(f"Missing CSV: {CSV_PATH}")
    if not PDF_ROOT.exists():
        raise SystemExit(f"Missing PDF root: {PDF_ROOT}")

    catalog = build_catalog()
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    stats = catalog["_schema"]["stats"]
    print(f"Catalog written: {CATALOG_PATH}")
    print(f"  Documents : {stats.get('total', 0)}")
    print(f"  With PDF  : {stats.get('with_pdf', 0)}")
    print(f"  Missing PDF: {stats.get('missing_pdf', 0)}")
    print(f"  in_force  : {stats.get('status:in_force', 0)}")
    print(f"  repealed  : {stats.get('status:repealed', 0)}")

    # Overlap with curated manifest
    if MANIFEST_PATH.exists():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        manifest_ids = {d["canonical_id"] for d in manifest.get("documents", [])}
        catalog_ids = {d["canonical_id"] for d in catalog["documents"]}
        print(f"  Manifest overlap (by canonical_id): {len(manifest_ids & catalog_ids)}/{len(manifest_ids)}")


if __name__ == "__main__":
    main()
