#!/usr/bin/env python3
"""
scripts/adapt_syrian_memory_2026.py
Converts results-2026.json (80 records) to legislation_master.json schema.
Output: data/syrian_memory_2026.json  (ready for etl_pipeline.py --manifest)
"""
from __future__ import annotations
import json, re
from pathlib import Path

INPUT  = "data/raw/Syria_law_Parlimant_1920-2024_ar/results-2026.json"
OUTPUT = "data/syrian_memory_2026.json"

TYPE_MAP = {
    "قرار":"decree","مرسوم":"decree","قانون":"legislation",
    "نظام":"regulation","تعميم":"circular","تنويه":"decree","بيان":"decree",
}
DOMAIN_KEYWORDS = {
    "استثمار":"investment","ضريبة":"tax","رسم":"tax",
    "مصرف":"financial","مالي":"financial","عقار":"property",
    "عمل":"labor","عمال":"labor","تجارة":"commercial",
    "جزائي":"criminal","جمارك":"administrative","منافذ":"administrative",
}
_NUM_RE = re.compile(r"رقم\s*/?\s*(\d+)\s*/?")

def _type(title, raw):
    for ar, en in TYPE_MAP.items():
        if ar in (raw or "") or ar in title: return en
    return "decree"

def _domain(title):
    for kw, d in DOMAIN_KEYWORDS.items():
        if kw in title: return d
    return "administrative"

def adapt():
    items = json.loads(Path(INPUT).read_text(encoding="utf-8"))
    if isinstance(items, dict):
        items = items.get("results", items.get("documents", []))
    documents = []
    for item in items:
        raw_id   = item["id"]
        title_ar = (item.get("title") or "").strip()
        text     = (item.get("text")  or "").strip()
        date     = (item.get("date")  or "")[:10]
        num_m    = _NUM_RE.search(title_ar)
        documents.append({
            "canonical_id":      f"SYR_OFFICIAL_{raw_id}",
            "title_ar":          title_ar,
            "title_en":          None,
            "law_number":        num_m.group(1) if num_m else "",
            "year":              int(date[:4]) if date[:4].isdigit() else 2026,
            "document_type":     _type(title_ar, item.get("type","")),
            "instrument_type":   (item.get("type") or "").strip(),
            "status":            "in_force",
            "domain":            _domain(title_ar),
            "scope":             "National",
            "issuer":            (item.get("issuer") or "").strip(),
            "promulgation_date": date or None,
            "adopted_date":      date or None,
            "effective_date":    date or None,
            "detail_url":        item.get("url", f"https://syrianmemory.org/archive/documents/{raw_id}"),
            "source_url":        item.get("url",""),
            "text_raw":          text,
            "files":             {"ar": None, "en": None},
        })
    Path(OUTPUT).write_text(
        json.dumps({"documents": documents}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Adapted {len(documents)} documents -> {OUTPUT}")
    for d in documents[:3]:
        print(f"  {d['canonical_id']} | {d['promulgation_date']} | {d['title_ar'][:55]}")

if __name__ == "__main__":
    adapt()
