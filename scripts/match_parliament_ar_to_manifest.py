#!/usr/bin/env python3
"""Match parliament Arabic PDFs to legislation_master.json entries.

Scans data/raw/Syria_law_Parlimant_1920-2024_ar and checks manifest files.ar paths.

Usage:
  python3 scripts/match_parliament_ar_to_manifest.py
  python3 scripts/match_parliament_ar_to_manifest.py --syria-law-only
  python3 scripts/match_parliament_ar_to_manifest.py --canonical-id SYR_LAW_25_2003_TAX_EVASION
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingestion"))

from law_text import en_translated_json_path, resolve_source  # noqa: E402

MANIFEST = ROOT / "data" / "legislation_master.json"
PARL_DIR = ROOT / "data" / "syria_law" / "legislation"
DEFAULT_REPORT = ROOT / "data" / "parliament_ar_match_report.json"

# Canonical IDs from SYRIA.LAW legislation PDF exports (deduplicated ~68 laws)
SYRIA_LAW_CANONICAL_IDS = {
    "SYR_LAW_84_1949_CIVIL",
    "SYR_LAW_33_2007_COMMERCIAL",
    "SYR_LAW_7_2008_COMPETITION",
    "SYR_LAW_34_2008_FOREIGN_BUSINESSES",
    "SYR_LAW_42_2006_ANTI_DUMPING",
    "SYR_LAW_3_2014_ELECTRONIC_COMMERCE",
    "SYR_DECREE_8_2021_CONSUMER_PROTECTION",
    "SYR_DECREE_15_2001_PUBLIC_TRANSACTIONS",
    "SYR_DECREE_20_1994",
    "SYR_DECREE_29_2011",
    "SYR_LAW_4_2008_ARBITRATION",
    "SYR_LAW_1_2016_CIVIL_PROCEDURE",
    "SYR_LAW_32_2019_COUNCIL_STATE",
    "SYR_LAW_359_1947_EVIDENCE",
    "SYR_DECREE_30_2010",
    "SYR_DECREE_98_1961",
    "SYR_LAW_112_1950_CRIMINAL_PROCEDURE",
    "SYR_LAW_148_1949_PENAL",
    "SYR_LAW_3_2013_ECONOMIC_CRIMINAL",
    "SYR_DECREE_33_2005_MONEY_LAUNDERING",
    "SYR_LAW_17_2010_LABOR",
    "SYR_LAW_50_2004_PUBLIC_EMPLOYMENT",
    "SYR_LAW_56_2004_AGRICULTURAL_RELATIONS",
    "SYR_LAW_92_1959",
    "SYR_LAW_59_1953_PERSONAL_STATUS",
    "SYR_LAW_13_2021_CIVIL_STATUS",
    "SYR_LAW_28_2001_BANKING",
    "SYR_LAW_24_2006_FOREIGN_EXCHANGE",
    "SYR_LAW_15_2012",
    "SYR_LAW_21_2014_BANKING_COURTS",
    "SYR_LAW_33_2009",
    "SYR_LAW_8_2021_MICROFINANCE",
    "SYR_DECREE_35_2005",
    "SYR_DECREE_54_2013",
    "SYR_DECREE_55_2006",
    "SYR_DECREE_56_2010",
    "SYR_DECREE_60_2007",
    "SYR_DECREE_88_2010",
    "SYR_LAW_43_2005_INSURANCE",
    "SYR_LAW_5_2017_INSURANCE_COURTS",
    "SYR_LAW_8_2007_TRADEMARK",
    "SYR_LAW_18_2012_PATENT",
    "SYR_DECREE_62_2013_COPYRIGHT",
    "SYR_LAW_18_2021",
    "SYR_LAW_32_2010_ELECTRICITY",
    "SYR_DECREE_18_1971",
    "SYR_DECREE_36_2001",
    "SYR_DECREE_57_2004",
    "SYR_DECREE_81_2010",
    "SYR_LAW_276_1969_NATIONALITY",
    "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
    "SYR_LAW_15_2008_PROPERTY_INVESTMENT",
    "SYR_LAW_20_2015_LANDLORD_TENANT",
    "SYR_LAW_161_1958",
    "SYR_DECREE_82_2010",
    "SYR_LAW_2_2005_PUBLIC_ENTITIES",
    "SYR_DECREE_5_2016_PPP",
    "SYR_LAW_51_2004_PUBLIC_PROCUREMENT",
    "SYR_LAW_24_2003_INCOME_TAX",
    "SYR_LAW_25_2003_TAX_EVASION",
    "SYR_LAW_38_2006_CUSTOMS",
    "SYR_LAW_1_1980",
    "SYR_LAW_15_2021_REAL_ESTATE_SALES_TAX",
    "SYR_LAW_17_2021_REAL_ESTATE_FEES",
    "SYR_DECREE_11_2015_CONSUMPTION_TAX",
    "SYR_DECREE_44_2005_STAMP_DUTY",
    "SYR_DECREE_53_2006",
    "SYR_DECREE_56_2004_INHERITANCE_TAX",
    "SYR_LAW_16_2021_RIDE_SHARING",
}


def _rel_path(abs_path: str) -> str:
    p = Path(abs_path)
    if p.is_absolute():
        try:
            return str(p.relative_to(ROOT)).replace("\\", "/")
        except ValueError:
            return str(p).replace("\\", "/")
    return str(p).replace("\\", "/")


def _row(doc: dict) -> dict | None:
    cid = doc.get("canonical_id")
    files = doc.get("files") or {}
    ar_rel = (files.get("ar") or "").strip()
    if not ar_rel:
        return None
    ar_abs = resolve_source(ar_rel)
    if not ar_abs:
        return None
    sidecar = en_translated_json_path(ar_abs)
    return {
        "canonical_id": cid,
        "law_number": doc.get("law_number"),
        "year": doc.get("year"),
        "title_ar": doc.get("title_ar"),
        "title_en": doc.get("title_en"),
        "domain": doc.get("domain"),
        "status": doc.get("status"),
        "ar_pdf": _rel_path(ar_abs),
        "en_pdf": (files.get("en") or None),
        "sidecar_en_json": _rel_path(sidecar),
        "has_sidecar_en": Path(sidecar).is_file(),
        "needs_translation": not Path(sidecar).is_file(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Match parliament AR PDFs to manifest")
    parser.add_argument("--canonical-id", action="append", dest="canonical_ids", default=[])
    parser.add_argument("--syria-law-only", action="store_true")
    parser.add_argument("--domain")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()

    with open(MANIFEST, encoding="utf-8") as f:
        docs = json.load(f)["documents"]

    parl_pdf_count = sum(1 for _ in (ROOT / "data/raw/Syria_law_Parlimant_1920-2024_ar").rglob("*.pdf"))

    matched: list[dict] = []
    missing_file: list[dict] = []
    no_ar_path = 0

    for doc in docs:
        cid = doc.get("canonical_id")
        if args.canonical_ids and cid not in args.canonical_ids:
            continue
        if args.syria_law_only and cid not in SYRIA_LAW_CANONICAL_IDS:
            continue
        if args.domain and doc.get("domain") != args.domain:
            continue

        files = doc.get("files") or {}
        ar_rel = (files.get("ar") or "").strip()
        if not ar_rel:
            no_ar_path += 1
            continue
        row = _row(doc)
        if row:
            matched.append(row)
        else:
            missing_file.append({
                "canonical_id": cid,
                "ar_pdf": ar_rel,
                "title_ar": doc.get("title_ar"),
            })

    syria_matched = [r for r in matched if r["canonical_id"] in SYRIA_LAW_CANONICAL_IDS]
    syria_missing = sorted(SYRIA_LAW_CANONICAL_IDS - {r["canonical_id"] for r in matched})

    report = {
        "parliament_pdfs_on_disk": parl_pdf_count,
        "manifest_docs_total": len(docs),
        "matched_ar_on_disk": len(matched),
        "manifest_ar_path_missing_file": len(missing_file),
        "manifest_no_ar_path": no_ar_path,
        "needs_translation": sum(1 for r in matched if r["needs_translation"]),
        "has_sidecar_en": sum(1 for r in matched if r["has_sidecar_en"]),
        "syria_law_priority_total": len(SYRIA_LAW_CANONICAL_IDS),
        "syria_law_priority_matched": len(syria_matched),
        "syria_law_priority_not_on_disk": syria_missing,
        "matched": sorted(matched, key=lambda r: (r.get("domain") or "", r["canonical_id"])),
        "missing_file": missing_file,
    }
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Parliament PDFs on disk     : {parl_pdf_count}")
    print(f"Manifest matched (AR exists)  : {len(matched)}")
    print(f"Needs EN sidecar translation  : {report['needs_translation']}")
    print(f"SYRIA.LAW priority matched    : {len(syria_matched)}/{len(SYRIA_LAW_CANONICAL_IDS)}")
    if syria_missing:
        print(f"SYRIA.LAW priority missing    : {', '.join(syria_missing)}")
    print(f"Report → {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
