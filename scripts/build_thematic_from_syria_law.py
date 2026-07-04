#!/usr/bin/env python3
"""Build data/thematic/*.json from SYRIA.LAW legislation topic exports.

Reads every PDF/HTML in data/syria_law/legislation/, matches laws to
law_catalog.json, and writes one thematic file per topic (Commercial Law,
Property Law, etc.) plus data/thematic/_routing_index.json for named-law routing.

Usage:
  python scripts/build_thematic_from_syria_law.py
  python scripts/build_thematic_from_syria_law.py --dry-run
  python scripts/build_thematic_from_syria_law.py --skip hlp.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEMATIC_DIR = ROOT / "data" / "thematic"
CATALOG_PATH = ROOT / "data" / "law_catalog.json"
MANIFEST_PATH = ROOT / "data" / "legislation_master.json"

# Extra colloquial Arabic names not always present in parliament PDF titles
_COLLOQUIAL_ALIASES: dict[str, list[str]] = {
    "SYR_LAW_42_2006_ANTI_DUMPING": ["قانون مكافحة الإغراق", "مكافحة الإغراق", "الإغراق"],
    "SYR_LAW_148_1949_PENAL": ["قانون العقوبات"],
    "SYR_LAW_17_2010_LABOR": ["قانون العمل"],
    "SYR_LAW_18_2021": [
        "قانون الاستثمار",
        "قانون تشجيع الاستثمار",
        "قانون الاستثمار 18",
        "law 18",
        "law 18/2021",
        "law 18 of 2021",
        "investment law 18",
        "قانون 18",
        "القانون 18",
        "القانون رقم 18",
    ],
    "SYR_OFFICIAL_686fcb8ddd30f322cf9a10f0": [
        "المرسوم 114",
        "المرسوم 114 لعام 2025",
        "المرسوم رقم 114",
        "المرسوم رقم 114 لعام 2025",
        "تعديل قانون الاستثمار",
        "decree 114",
        "decree 114 of 2025",
        "decree 114/2025",
        "investment law amendment",
        "amendment to the investment law",
    ],
    "SYR_LAW_11_2011_FOREIGN_OWNERSHIP": ["قانون تملك غير السوريين", "الملكية الأجنبية"],
    "SYR_LAW_276_1969_NATIONALITY": ["قانون الجنسية"],
    "SYR_LAW_51_2004_PUBLIC_PROCUREMENT": ["قانون المناقصات", "قانون الصفقات العامة"],
    "SYR_DECREE_62_2013_COPYRIGHT": ["قانون الملكية الفكرية", "قانون حق المؤلف"],
    "SYR_LAW_43_2005_INSURANCE": ["قانون التأمين"],
    "SYR_LAW_41_2004": [
        "قانون الحدود",
        "قانون المناطق الحدودية",
        "قانون تحديد المناطق الحدودية",
        "border law",
    ],
    "SYR_LAW_5_2016": [
        "law 5",
        "law 5/2016",
        "ppp law",
        "public private partnership law",
        "قانون 5",
        "القانون 5",
        "القانون رقم 5",
        "قانون التشاركية",
    ],
    "SYR_DECREE_18_1971": [
        "المناطق الحرة",
        "المناطق الحره",
        "المنطقة الحرة",
        "المنطقه الحره",
        "قانون المناطق الحرة",
        "قانون المنطقة الحرة",
        "free zones",
        "free zone",
        "free zones law",
        "law 18/1971",
        "decree 18/1971",
        "decree 18 of 1971",
        "قانون 18 لعام 1971",
    ],
}

# Curated packs we do not overwrite by default
_PRESERVE = {"hlp.json"}

_TOPIC_AR_LABELS = {
    "Civil Code": "القانون المدني",
    "Commercial Law": "القانون التجاري",
    "Company Law": "قانون الشركات",
    "Property Law": "قانون الملكية",
    "Family Law": "قانون الأحوال الشخصية",
    "Employment Law": "قانون العمل",
    "Criminal Law": "قانون العقوبات",
    "Taxation Law": "القانون الضريبي",
    "Investment Laws": "قانون الاستثمار",
    "Finance": "القانون المالي",
    "Court System": "النظام القضائي",
    "Nationality Law": "قانون الجنسية",
    "Transport Law": "قانون النقل",
    "Insurance Law": "قانون التأمين",
    "Intellectual Property Law": "قانون الملكية الفكرية",
    "Public Procurement Law": "قانون المناقصات",
}


def _load_parser():
    path = ROOT / "scripts" / "parse_syria_law.py"
    spec = importlib.util.spec_from_file_location("parse_syria_law", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _slug(topic: str) -> str:
    s = topic.lower().strip()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def _issue_area(topic: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", topic.upper()).strip("_")


def _summary(text: str | None, limit: int = 480) -> str:
    if not text:
        return ""
    one = re.sub(r"\s+", " ", text.strip())
    if len(one) <= limit:
        return one
    return one[: limit - 1].rsplit(" ", 1)[0] + "…"


def _dedupe(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        s = (item or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _extract_ar_law_phrases(text: str) -> list[str]:
    """Pull 'قانون …' phrases useful for named-law routing."""
    if not text:
        return []
    phrases: list[str] = []
    for m in re.finditer(r"قانون\s+[\u0600-\u06FF\s]{2,40}", text):
        phrase = re.sub(r"\s+", " ", m.group(0)).strip()
        if len(phrase) >= 6 and phrase not in phrases:
            phrases.append(phrase)
    return phrases


def _topic_aliases(topic: str, domain: str) -> list[str]:
    aliases = [topic, topic.lower()]
    for word in re.findall(r"[A-Za-z]{4,}", topic):
        aliases.append(word.lower())
    if domain:
        aliases.append(domain)
    ar_map = {
        "Civil Code": ["القانون المدني", "مدني", "قانون مدني"],
        "Commercial Law": ["تجاري", "قانون التجارة", "القانون التجاري"],
        "Company Law": ["شركات", "قانون الشركات", "قانون شركات"],
        "Property Law": ["ملكية", "عقار", "قانون الملكية"],
        "Family Law": ["أحوال شخصية", "أسرة", "قانون الأحوال الشخصية"],
        "Employment Law": ["عمل", "عمال", "قانون العمل"],
        "Criminal Law": ["جزائي", "عقوبات", "قانون العقوبات"],
        "Taxation Law": ["ضريبة", "جمارك", "قانون الضرائب"],
        "Investment Laws": ["استثمار", "قانون الاستثمار"],
        "Finance": ["مالية", "مصرف", "مصرفي"],
        "Court System": ["محاكم", "قضاء", "قضائي", "النظام القضائي"],
        "Nationality Law": ["جنسية", "قانون الجنسية"],
        "Transport Law": ["نقل", "قانون النقل"],
        "Insurance Law": ["تأمين", "قانون التأمين"],
        "Intellectual Property Law": ["ملكية فكرية", "قانون الملكية الفكرية"],
        "Public Procurement Law": ["مناقصات", "مشتريات", "قانون المناقصات"],
    }
    aliases.extend(ar_map.get(topic, []))
    label_ar = _TOPIC_AR_LABELS.get(topic)
    if label_ar:
        aliases.append(label_ar)
    return _dedupe(aliases)


def _load_manifest_titles() -> dict[str, str]:
    if not MANIFEST_PATH.is_file():
        return {}
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, str] = {}
    docs = data.get("documents", [])
    if isinstance(docs, dict):
        docs = docs.values()
    for doc in docs:
        cid = doc.get("canonical_id")
        title_ar = (doc.get("title_ar") or "").strip()
        if cid and title_ar:
            out[cid] = title_ar
    return out


def _entry_aliases(row: dict, cat_doc: dict | None, manifest_titles: dict[str, str], cid: str) -> list[str]:
    aliases: list[str] = []
    ref = (row.get("reference") or "").strip()
    title_en = (row.get("title_en") or "").strip()
    if ref:
        aliases.append(ref)
    if title_en:
        aliases.append(title_en)
        if " law" in title_en.lower():
            aliases.append(title_en.replace(" Law", "").strip())

    title_ar = manifest_titles.get(cid) or (cat_doc or {}).get("title_ar") or ""
    if title_ar:
        aliases.append(title_ar)
        aliases.extend(_extract_ar_law_phrases(title_ar))

    summary_ar = (cat_doc or {}).get("title_ar") or ""
    if row.get("summary_ar"):
        summary_ar = row["summary_ar"]
    if summary_ar:
        aliases.append(summary_ar)
        aliases.extend(_extract_ar_law_phrases(summary_ar))

    m = re.search(r"(\d+)\s*/\s*(\d{4})", ref)
    if m:
        num, year = m.group(1), m.group(2)
        aliases.extend([
            f"{num}/{year}",
            f"law {num}/{year}",
            f"Law {num}/{year}",
            f"Legislative Decree {num}/{year}",
            f"مرسوم {num}/{year}",
            f"القانون {num}/{year}",
        ])

    aliases.extend(_COLLOQUIAL_ALIASES.get(cid, []))
    return _dedupe(aliases)


def _law_hint_from_row(row: dict, cat_doc: dict | None) -> str:
    ref = (row.get("reference") or "").strip()
    if ref:
        return ref
    if cat_doc and cat_doc.get("reference"):
        return str(cat_doc["reference"])
    title_en = (row.get("title_en") or "").strip()
    return title_en or ""


def _build_catalog_indexes(catalog_docs: list[dict], psl) -> tuple[dict, dict]:
    strict: dict[tuple, list[dict]] = defaultdict(list)
    loose: dict[tuple, list[dict]] = defaultdict(list)
    for doc in catalog_docs:
        key = psl._catalog_match_key(doc)
        if key:
            strict[key].append(doc)
        ny = psl._catalog_num_year_key(doc)
        if ny:
            loose[ny].append(doc)
    return strict, loose


def _related_canonical_ids(cid: str, row: dict, loose: dict, psl) -> list[str]:
    parsed = psl.parse_reference(row.get("reference", ""))
    if not parsed:
        return []
    _, num, year = parsed
    matches = loose.get((num, year), [])
    ids: list[str] = []
    for m in matches:
        if isinstance(m, dict):
            mid = m.get("canonical_id")
        else:
            mid = m
        if mid and mid != cid:
            ids.append(mid)
    return _dedupe(ids)


def _resolve_canonical(enrichment: dict, strict, loose, psl) -> tuple[str | None, dict | None]:
    parsed = psl.parse_reference(enrichment.get("reference", ""))
    if not parsed:
        return None, None
    instrument, num, year = parsed
    doc = psl._pick_catalog_doc(
        strict.get((instrument, num, year), []),
        loose.get((num, year), []),
        enrichment,
        instrument,
    )
    if not doc:
        return None, None
    return doc["canonical_id"], doc


def _append_manifest_only_entries(all_entries: list[dict], manifest_titles: dict[str, str]) -> None:
    """Add enriched manifest laws missing from SYRIA.LAW PDF parse (e.g. Law 18/2021)."""
    seen = {e["canonical_id"] for e in all_entries}
    if not MANIFEST_PATH.is_file():
        return
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except Exception:
        return
    docs = manifest.get("documents", [])
    if isinstance(docs, dict):
        docs = docs.values()
    for doc in docs:
        cid = doc.get("canonical_id")
        if not cid or cid in seen:
            continue
        if not doc.get("syria_law_source") and not doc.get("enriched_by"):
            continue
        ref = (doc.get("reference") or "").strip()
        title_en = (doc.get("title_en") or "").strip()
        aliases = _dedupe([
            ref,
            title_en,
            manifest_titles.get(cid, ""),
            doc.get("title_ar", ""),
            *(_COLLOQUIAL_ALIASES.get(cid, [])),
        ])
        m = re.search(r"(\d+)\s*/\s*(\d{4})", ref)
        if m:
            num, year = m.group(1), m.group(2)
            aliases.extend([f"{num}/{year}", f"law {num}/{year}", f"Law {num}/{year}"])
        entry = {
            "canonical_id": cid,
            "subtopic": title_en or ref,
            "thematic_tags": doc.get("topics") or [],
            "summary_en": _summary(doc.get("relevant_provisions") or title_en),
            "query_aliases": _dedupe(aliases),
            "syria_law_topic": (doc.get("topics") or ["Manifest"])[0] if doc.get("topics") else "Manifest",
            "syria_law_source": doc.get("syria_law_source"),
            "reference": ref,
            "law_hint": ref or title_en,
        }
        if doc.get("title_ar"):
            entry["summary_ar"] = doc["title_ar"]
        all_entries.append(entry)
        seen.add(cid)


def _build_routing_index(all_entries: list[dict]) -> dict:
    equivalents: dict[str, list[str]] = defaultdict(list)
    named_laws: list[dict] = []

    for entry in all_entries:
        cid = entry["canonical_id"]
        related = entry.get("related_canonical_ids") or []
        for rel in related:
            if rel not in equivalents[cid]:
                equivalents[cid].append(rel)
            if cid not in equivalents[rel]:
                equivalents[rel].append(cid)

        named_laws.append({
            "canonical_id": cid,
            "law_hint": entry.get("law_hint") or entry.get("reference") or entry.get("subtopic", ""),
            "aliases": entry.get("query_aliases") or [],
            "topic": entry.get("syria_law_topic"),
        })

    return {
        "_meta": {
            "source": "build_thematic_from_syria_law.py",
            "notes": "Named-law routing index — do not edit by hand; re-run build script.",
        },
        "document_equivalents": dict(equivalents),
        "named_laws": named_laws,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build thematic JSON from SYRIA.LAW legislation topics")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip", action="append", default=[], help="Filename(s) to skip, e.g. hlp.json")
    parser.add_argument("--out-dir", type=Path, default=THEMATIC_DIR)
    args = parser.parse_args()

    skip = _PRESERVE | set(args.skip)
    psl = _load_parser()

    if not MANIFEST_PATH.exists():
        print(f"Missing manifest: {MANIFEST_PATH}", file=sys.stderr)
        return 1

    enrichments = psl.parse_legislation_exports()
    catalog = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_titles = _load_manifest_titles()
    docs = catalog.get("documents", [])
    if isinstance(docs, dict):
        docs = list(docs.values())
    strict, loose = _build_catalog_indexes(docs, psl)

    by_topic: dict[str, list[dict]] = defaultdict(list)
    all_entries: list[dict] = []
    unmatched: list[dict] = []

    for row in enrichments:
        cid, cat_doc = _resolve_canonical(row, strict, loose, psl)
        topic = row["topic"]
        if not cid:
            unmatched.append(row)
            continue
        tag = _slug(topic)
        entry = {
            "canonical_id": cid,
            "subtopic": row.get("title_en") or row.get("reference", ""),
            "thematic_tags": [tag, psl.TOPIC_DOMAIN.get(topic, "general")],
            "summary_en": _summary(row.get("relevant_provisions") or row.get("title_en")),
            "query_aliases": _entry_aliases(row, cat_doc, manifest_titles, cid),
            "syria_law_topic": topic,
            "syria_law_source": row.get("source_file"),
            "reference": row.get("reference", ""),
            "law_hint": _law_hint_from_row(row, cat_doc),
        }
        if cat_doc and cat_doc.get("title_ar"):
            entry["summary_ar"] = cat_doc["title_ar"]
        related = _related_canonical_ids(cid, row, loose, psl)
        if related:
            entry["related_canonical_ids"] = related
        by_topic[topic].append(entry)
        all_entries.append(entry)

    _append_manifest_only_entries(all_entries, manifest_titles)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    for topic in sorted(by_topic):
        entries = by_topic[topic]
        fname = f"{_slug(topic)}.json"
        if fname in skip:
            print(f">>> SKIP {fname} (preserved)")
            continue
        domain = psl.TOPIC_DOMAIN.get(topic, "general")
        label_ar = _TOPIC_AR_LABELS.get(topic, "")
        payload = {
            "_meta": {
                "issue_area": _issue_area(topic),
                "label_en": topic,
                "label_ar": label_ar,
                "domain": domain,
                "syria_law_source_dir": "data/syria_law/legislation",
                "query_aliases": _topic_aliases(topic, domain),
                "notes": "Auto-generated from SYRIA.LAW legislation export. Edit freely; re-run build to refresh.",
            },
            "entries": [{k: v for k, v in e.items() if k not in ("reference", "law_hint")} for e in entries],
        }
        out_path = args.out_dir / fname
        print(f">>> {fname}: {len(entries)} law(s) [{topic}]")
        if not args.dry_run:
            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            written += 1

    routing = _build_routing_index(all_entries)
    routing_path = args.out_dir / "_routing_index.json"
    print(f">>> _routing_index.json: {len(routing['named_laws'])} named law(s)")
    if not args.dry_run:
        routing_path.write_text(json.dumps(routing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\n>>> Parsed {len(enrichments)} SYRIA.LAW profiles across {len(by_topic)} topic(s)")
    print(f">>> Wrote {written} thematic file(s) to {args.out_dir}")
    if unmatched:
        print(f">>> Unmatched to catalog: {len(unmatched)}")
        for row in unmatched[:8]:
            print(f"    - {row.get('reference')} ({row.get('topic')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
