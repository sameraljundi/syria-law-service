#!/usr/bin/env python3
"""
scripts/build_guides_manifest.py

Step 1 of 2: Extract text from every guide PDF and write
data/business_guides_master.json with real content chunks.

Step 2 is: python ingestion/business_guides_ingest.py

Run: python scripts/build_guides_manifest.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# ── resolve project root ───────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ingestion"))
from etl_pipeline import read_file, chunk_fixed_size  # noqa: E402

GUIDES_DIR   = ROOT / "data" / "raw" / "investor Guide English"
MANIFEST_OUT = ROOT / "data" / "business_guides_master.json"

# ── static metadata for each guide ────────────────────────────────────────────
GUIDE_META = [
    {
        "canonical_id":      "SYR_GUIDE_BANKING",
        "doc_id":            "SYR_GUIDE_BANKING",
        "guide_type":        "sector_guide",
        "source_file":       "banking-sector_en.pdf",
        "title_en":          "Banking Sector Investment Guide",
        "title_ar":          "دليل الاستثمار في القطاع المصرفي",
        "sector":            "banking",
        "domain":            "financial",
        "keywords_en":       ["banking", "license", "capital", "ownership", "compliance"],
        "keywords_ar":       ["مصرفي", "ترخيص", "رأس المال", "الملكية", "الامتثال"],
        "query_aliases":     ["banking sector guide", "banking investment guide",
                              "دليل القطاع المصرفي", "دليل الاستثمار المصرفي"],
    },
    {
        "canonical_id":      "SYR_GUIDE_ELECTRICITY",
        "doc_id":            "SYR_GUIDE_ELECTRICITY",
        "guide_type":        "sector_guide",
        "source_file":       "electricity-sector_en.pdf",
        "title_en":          "Electricity Sector Investment Guide",
        "title_ar":          "دليل الاستثمار في قطاع الكهرباء",
        "sector":            "energy",
        "domain":            "infrastructure",
        "keywords_en":       ["electricity", "grid", "license", "approval", "project"],
        "keywords_ar":       ["الكهرباء", "الشبكة", "ترخيص", "موافقة", "مشروع"],
        "query_aliases":     ["electricity sector guide", "electricity investment guide",
                              "دليل قطاع الكهرباء"],
    },
    {
        "canonical_id":      "SYR_GUIDE_GAS",
        "doc_id":            "SYR_GUIDE_GAS",
        "guide_type":        "sector_guide",
        "source_file":       "gas-sector_en.pdf",
        "title_en":          "Gas Sector Investment Guide",
        "title_ar":          "دليل الاستثمار في قطاع الغاز",
        "sector":            "energy",
        "domain":            "infrastructure",
        "keywords_en":       ["gas", "pipeline", "license", "approval", "energy"],
        "keywords_ar":       ["غاز", "خط أنابيب", "ترخيص", "موافقة", "طاقة"],
        "query_aliases":     ["gas sector guide", "gas investment guide",
                              "دليل قطاع الغاز"],
    },
    {
        "canonical_id":      "SYR_GUIDE_OIL",
        "doc_id":            "SYR_GUIDE_OIL",
        "guide_type":        "sector_guide",
        "source_file":       "oil-sector_en.pdf",
        "title_en":          "Oil Sector Investment Guide",
        "title_ar":          "دليل الاستثمار في قطاع النفط",
        "sector":            "energy",
        "domain":            "infrastructure",
        "keywords_en":       ["oil", "petroleum", "license", "exploration", "production"],
        "keywords_ar":       ["نفط", "بترول", "ترخيص", "استكشاف", "إنتاج"],
        "query_aliases":     ["oil sector guide", "oil investment guide",
                              "دليل قطاع النفط"],
    },
    {
        "canonical_id":      "SYR_GUIDE_REAL_ESTATE",
        "doc_id":            "SYR_GUIDE_REAL_ESTATE",
        "guide_type":        "sector_guide",
        "source_file":       "real-estate-sector_en.pdf",
        "title_en":          "Real Estate Sector Investment Guide",
        "title_ar":          "دليل الاستثمار في قطاع العقارات",
        "sector":            "real_estate",
        "domain":            "property",
        "keywords_en":       ["real estate", "property", "registration", "ownership", "license"],
        "keywords_ar":       ["عقارات", "ملكية", "تسجيل", "ترخيص"],
        "query_aliases":     ["real estate sector guide", "property investment guide",
                              "دليل قطاع العقارات"],
    },
    {
        "canonical_id":      "SYR_GUIDE_TELECOM",
        "doc_id":            "SYR_GUIDE_TELECOM",
        "guide_type":        "sector_guide",
        "source_file":       "telecom-technology-sector_en.pdf",
        "title_en":          "Telecom & Technology Sector Investment Guide",
        "title_ar":          "دليل الاستثمار في قطاع الاتصالات والتكنولوجيا",
        "sector":            "telecom",
        "domain":            "commercial",
        "keywords_en":       ["telecom", "technology", "license", "spectrum", "ICT"],
        "keywords_ar":       ["اتصالات", "تكنولوجيا", "ترخيص", "طيف"],
        "query_aliases":     ["telecom sector guide", "technology investment guide",
                              "دليل قطاع الاتصالات"],
    },
    {
        "canonical_id":      "SYR_GUIDE_HANDBOOK",
        "doc_id":            "SYR_GUIDE_HANDBOOK",
        "guide_type":        "handbook",
        "source_file":       "the-investors-handbook_en.pdf",
        "title_en":          "The Investor's Handbook",
        "title_ar":          "دليل المستثمر",
        "sector":            "general",
        "domain":            "investment",
        "keywords_en":       ["investor", "procedure", "license", "guide", "registration"],
        "keywords_ar":       ["مستثمر", "إجراء", "ترخيص", "دليل", "تسجيل"],
        "query_aliases":     ["investor handbook", "investment guide",
                              "دليل المستثمر"],
    },
]

COMMON_FIELDS = {
    "status":            "in_force",
    "validity":          "Guide Effective",
    "scope":             "National",
    "source_language":   "en",
    "language_coverage": "en_ar",
    "has_pdf":           True,
    "summary_ar":        "",   # populated manually or via translation pipeline
    "text_ar":           "",
    "keywords_ar":       [],
}


def build_sections(chunks: dict, meta: dict) -> list[dict]:
    """Convert raw chunks dict → sections list with real extracted text."""
    sections = []
    for chunk_id, text in chunks.items():
        # derive a readable title from the first non-empty line of the chunk
        first_line = next(
            (ln.strip() for ln in text.splitlines() if ln.strip()), chunk_id
        )
        title_en = first_line[:80] + ("…" if len(first_line) > 80 else "")

        sections.append({
            "chunk_id":         chunk_id,
            "chunk_title_en":   title_en,
            "chunk_title_ar":   "",
            "chunk_summary_en": text[:200].replace("\n", " ").strip() + "…",
            "chunk_summary_ar": "",
            "text_en":          text,
            "text_ar":          "",
            "keywords_en":      meta.get("keywords_en", []),
            "keywords_ar":      meta.get("keywords_ar", []),
        })
    return sections


def build_manifest() -> None:
    documents = []
    total_chunks = 0

    for meta in GUIDE_META:
        pdf_path = GUIDES_DIR / meta["source_file"]
        if not pdf_path.is_file():
            print(f"  [SKIP] PDF not found: {pdf_path}")
            continue

        print(f"\n>>> {meta['doc_id']}")
        text = read_file(str(pdf_path))
        if not text.strip():
            print(f"  [ERROR] Empty text extracted from: {pdf_path.name}")
            continue

        chunks = chunk_fixed_size(text)
        print(f"  Extracted {len(chunks)} chunks  ({len(text):,} chars)")
        total_chunks += len(chunks)

        # first chunk's opening lines → auto-summary
        first_chunk_text = next(iter(chunks.values()), "")
        auto_summary = first_chunk_text[:300].replace("\n", " ").strip()

        doc = {
            **COMMON_FIELDS,
            **{k: v for k, v in meta.items()},  # meta overrides common fields
            "files": {
                "en": str(GUIDES_DIR.relative_to(ROOT) / meta["source_file"]),
                "ar": None,
            },
            "summary_en": auto_summary,
            "sections":   build_sections(chunks, meta),
        }
        documents.append(doc)

    manifest = {
        "_schema": {
            "description":   "Business Guides master manifest — auto-generated from PDFs.",
            "generated_at":  datetime.now(timezone.utc).isoformat(),
            "generator":     "scripts/build_guides_manifest.py",
            "paired_language_metadata": False,
            "stats": {
                "total_documents":   len(documents),
                "total_chunks":      total_chunks,
            },
        },
        "documents": documents,
    }

    MANIFEST_OUT.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n✓ Wrote {MANIFEST_OUT}")
    print(f"  Documents : {len(documents)}")
    print(f"  Total chunks: {total_chunks}")
    print(f"\nNext step → python ingestion/business_guides_ingest.py")


if __name__ == "__main__":
    build_manifest()
