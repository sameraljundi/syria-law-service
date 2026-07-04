#!/usr/bin/env python3
"""Parse saved SYRIA.LAW legislation exports and merge enrichment into law_catalog.json."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGISLATION_DIR = ROOT / "data" / "syria_law" / "legislation"
CASE_LAW_DIR = ROOT / "data" / "syria_law" / "case_law"
ENRICHMENT_PATH = ROOT / "data" / "syria_law_enrichment.json"
CATALOG_PATH = ROOT / "data" / "law_catalog.json"
MANIFEST_PATH = ROOT / "data" / "ingestion_manifest.json"

TOPIC_DOMAIN = {
    "Court System": "administrative",
    "Civil Code": "civil",
    "Commercial Law": "commercial",
    "Company Law": "commercial",
    "Investment Laws": "investment",
    "Property Law": "civil",
    "Intellectual Property Law": "intellectual_property",
    "Finance": "financial",
    "Insurance Law": "commercial",
    "Transport Law": "administrative",
    "Employment Law": "labor",
    "Public Procurement Law": "administrative",
    "Taxation Law": "tax",
    "Family Law": "personal_status",
    "Nationality Law": "civil",
    "Criminal Law": "criminal",
}

REF_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Legislative\s+Decree\s+(\d+)\s*/\s*(\d{4})", re.I), "Legislative Decree"),
    (re.compile(r"Law\s+(\d+)\s*/\s*(\d{4})", re.I), "Law"),
    (re.compile(r"Laws\s+(\d+)\s*/\s*(\d{4})", re.I), "Law"),
    (re.compile(r"Decree\s+(\d+)\s*/\s*(\d{4})", re.I), "Decree"),
    (re.compile(r"Regulation\s+(\d+)\s*/\s*(\d{4})", re.I), "Regulation"),
    (re.compile(r"DSE\s+Regulation\s+(\d+)\s*/\s*(\d{4})", re.I), "Regulation"),
]


def _normalize_num(num: str) -> str:
    num = (num or "").strip()
    if not num or num == "0":
        return "0"
    return str(int(num)) if num.isdigit() else num


def parse_reference(reference: str) -> tuple[str, str, int] | None:
    ref = (reference or "").strip()
    if not ref:
        return None
    for pattern, instrument in REF_PATTERNS:
        m = pattern.search(ref)
        if m:
            return instrument, _normalize_num(m.group(1)), int(m.group(2))
    return None


def _topic_from_filename(path: Path) -> str:
    name = path.stem
    if "|" in name:
        return name.split("|", 1)[0].strip()
    return name.replace(" SYRIA.LAW", "").strip()


def _normalize_pdf_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"DATE OF\s*\n\s*PROMULGATION", "DATE OF PROMULGATION", text)
    text = re.sub(r"RELEVANT\s*\n\s*PROVISIONS", "RELEVANT PROVISIONS", text)
    text = re.sub(r"RELATED\s*\n\s*LEGISLATION", "RELATED LEGISLATION", text)
    text = re.sub(r"HISTORICAL\s*\n\s*CONTEXT", "HISTORICAL CONTEXT", text)
    # Drop footer/nav noise after last law block when possible
    text = re.split(r"\nHome\s+Legislation\s+Case Law", text, maxsplit=1)[0]
    return text


def _extract_field(block: str, field: str) -> str:
    fields = (
        "REFERENCE",
        "DATE OF PROMULGATION",
        "RELEVANT PROVISIONS",
        "RELATED LEGISLATION",
        "HISTORICAL CONTEXT",
    )
    if field not in fields:
        return ""
    idx = fields.index(field)
    next_fields = fields[idx + 1 :]
    if next_fields:
        stop = "|".join(re.escape(f) for f in next_fields)
        pat = rf"{re.escape(field)}\s*\n?(.*?)(?=\n(?:{stop})\b|\Z)"
    else:
        pat = rf"{re.escape(field)}\s*\n?(.*)\Z"
    m = re.search(pat, block, re.S | re.I)
    if not m:
        return ""
    value = m.group(1).strip()
    if value.upper().startswith(("HISTORICAL CONTEXT", "REFERENCE", "DATE OF PROMULGATION", "RELEVANT PROVISIONS")):
        return ""
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value


def _parse_pdf_laws(path: Path, topic: str) -> list[dict]:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:
        raise SystemExit("PyMuPDF required: pip install PyMuPDF") from exc

    doc = fitz.open(path)
    text = "\n".join(page.get_text() for page in doc)
    doc.close()
    text = _normalize_pdf_text(text)

    laws: list[dict] = []
    for block in re.split(r"\nLAW\s+", text):
        block = block.strip()
        if not block or block.startswith("Home "):
            continue
        title_line = block.split("\n", 1)[0].strip()
        if not title_line or title_line.upper() in {"LAW", "REFERENCE"}:
            continue
        reference = _extract_field(block, "REFERENCE")
        if not reference:
            continue
        laws.append(
            {
                "topic": topic,
                "title_en": title_line,
                "reference": reference.strip(),
                "date_of_promulgation": _extract_field(block, "DATE OF PROMULGATION").strip() or None,
                "relevant_provisions": _extract_field(block, "RELEVANT PROVISIONS").strip() or None,
                "related_legislation": _extract_field(block, "RELATED LEGISLATION").strip() or None,
                "historical_context": _extract_field(block, "HISTORICAL CONTEXT").strip() or None,
                "source_file": str(path.relative_to(ROOT)),
                "source": "SYRIA.LAW",
            }
        )
    return laws


def _parse_html_laws(path: Path, topic: str) -> list[dict]:
    try:
        from bs4 import BeautifulSoup
    except ImportError as exc:
        raise SystemExit("beautifulsoup4 required: pip install beautifulsoup4") from exc

    soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
    laws: list[dict] = []
    for table in soup.find_all("table"):
        row_map: dict[str, str] = {}
        title_en = ""
        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            key = tds[0].get_text(" ", strip=True).upper()
            if key == "LAW":
                h4 = tds[1].find("h4")
                title_en = (h4 or tds[1]).get_text(" ", strip=True)
            else:
                row_map[key] = tds[1].get_text("\n", strip=True)
        reference = row_map.get("REFERENCE", "").strip()
        if not reference:
            continue
        reference = unescape(re.sub(r"\s+", " ", reference))
        laws.append(
            {
                "topic": topic,
                "title_en": title_en,
                "reference": reference,
                "date_of_promulgation": row_map.get("DATE OF PROMULGATION", "").strip() or None,
                "relevant_provisions": row_map.get("RELEVANT PROVISIONS", "").strip() or None,
                "related_legislation": row_map.get("RELATED LEGISLATION", "").strip() or None,
                "historical_context": row_map.get("HISTORICAL CONTEXT", "").strip() or None,
                "source_file": str(path.relative_to(ROOT)),
                "source": "SYRIA.LAW",
            }
        )
    return laws


def parse_legislation_exports() -> list[dict]:
    if not LEGISLATION_DIR.exists():
        raise SystemExit(f"Missing directory: {LEGISLATION_DIR}")

    all_laws: list[dict] = []
    for path in sorted(LEGISLATION_DIR.iterdir()):
        if path.name.startswith("."):
            continue
        topic = _topic_from_filename(path)
        if path.suffix.lower() == ".html":
            all_laws.extend(_parse_html_laws(path, topic))
        elif path.suffix.lower() == ".pdf":
            all_laws.extend(_parse_pdf_laws(path, topic))
    return all_laws


INSTRUMENT_GROUPS = (
    {"Law", "Legislative Decree", "Decree", "Law by Decree", "Parliamentary Decree", "Republican Decision"},
)


def _instruments_compatible(a: str, b: str) -> bool:
    return a == b or (a in INSTRUMENT_GROUPS[0] and b in INSTRUMENT_GROUPS[0])


def _catalog_match_key(doc: dict) -> tuple | None:
    inst = doc.get("instrument_type")
    num = _normalize_num(str(doc.get("law_number", "")))
    year = doc.get("year")
    if inst and year is not None:
        return (inst, num, int(year))
    return None


def _catalog_num_year_key(doc: dict) -> tuple | None:
    num = _normalize_num(str(doc.get("law_number", "")))
    year = doc.get("year")
    if year is not None and num not in ("", "0"):
        return (num, int(year))
    return None


def _title_score(doc: dict, enrichment: dict) -> int:
    title = (enrichment.get("title_en") or "").lower()
    if not title:
        return 0
    score = 0
    for field in ("title_en", "title_ar", "canonical_id"):
        text = (doc.get(field) or "").lower()
        for word in re.findall(r"[a-z\u0600-\u06ff]{4,}", title):
            if word in text:
                score += 2
    return score


def _pick_from_candidates(candidates: list[dict], enrichment: dict, instrument: str = "") -> dict | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    scored = sorted(
        candidates,
        key=lambda d: (
            _title_score(d, enrichment),
            1 if instrument and _instruments_compatible(d.get("instrument_type", ""), instrument) else 0,
        ),
        reverse=True,
    )
    return scored[0]


def _pick_catalog_doc(
    strict: list[dict],
    loose: list[dict],
    enrichment: dict,
    instrument: str,
) -> dict | None:
    return _pick_from_candidates(strict or loose, enrichment, instrument)


def _apply_enrichment(doc: dict, enrichment: dict) -> None:
    topic = enrichment["topic"]
    topics = doc.setdefault("topics", [])
    if topic not in topics:
        topics.append(topic)

    domain = TOPIC_DOMAIN.get(topic)
    if domain and not doc.get("domain"):
        doc["domain"] = domain

    for field in (
        "title_en",
        "reference",
        "date_of_promulgation",
        "relevant_provisions",
        "related_legislation",
        "historical_context",
    ):
        val = enrichment.get(field)
        if val:
            doc[field] = val

    doc["syria_law_source"] = enrichment.get("source_file")
    doc["enriched_by"] = "SYRIA.LAW"


def merge_into_catalog(enrichments: list[dict]) -> tuple[int, int, list[dict]]:
    if not CATALOG_PATH.exists():
        raise SystemExit(f"Missing catalog: {CATALOG_PATH}. Run scripts/build_catalog.py first.")

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    strict_index: dict[tuple, list[dict]] = defaultdict(list)
    loose_index: dict[tuple, list[dict]] = defaultdict(list)
    for doc in catalog.get("documents", []):
        key = _catalog_match_key(doc)
        if key:
            strict_index[key].append(doc)
        ny = _catalog_num_year_key(doc)
        if ny:
            loose_index[ny].append(doc)

    matched = 0
    unmatched: list[dict] = []
    for enrichment in enrichments:
        parsed = parse_reference(enrichment.get("reference", ""))
        if not parsed:
            unmatched.append({**enrichment, "reason": "unparsed_reference"})
            continue
        instrument, num, year = parsed
        strict = strict_index.get((instrument, num, year), [])
        loose = loose_index.get((num, year), [])
        doc = _pick_catalog_doc(strict, loose, enrichment, instrument)
        if not doc:
            unmatched.append({**enrichment, "reason": "no_catalog_match"})
            continue
        _apply_enrichment(doc, enrichment)
        matched += 1

    schema = catalog.setdefault("_schema", {})
    schema["syria_law_enrichment"] = {
        "merged_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "matched": matched,
        "unmatched": len(unmatched),
        "source_dir": str(LEGISLATION_DIR.relative_to(ROOT)),
    }
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return matched, len(unmatched), unmatched


def merge_into_manifest(enrichments: list[dict]) -> int:
    if not MANIFEST_PATH.exists():
        return 0

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {d["canonical_id"]: d for d in manifest.get("documents", [])}
    strict_index: dict[tuple, list[str]] = defaultdict(list)
    loose_index: dict[tuple, list[str]] = defaultdict(list)
    for cid, doc in by_id.items():
        inst = doc.get("instrument_type")
        num = _normalize_num(str(doc.get("law_number", "")))
        year = doc.get("year")
        if inst and year is not None:
            strict_index[(inst, num, int(year))].append(cid)
        elif cid.startswith("SYR_LAW_"):
            strict_index[("Law", num, int(year))].append(cid)
        elif cid.startswith("SYR_DECREE_"):
            strict_index[("Legislative Decree", num, int(year))].append(cid)
        if year is not None and num not in ("", "0"):
            loose_index[(num, int(year))].append(cid)

    updated = 0
    for enrichment in enrichments:
        parsed = parse_reference(enrichment.get("reference", ""))
        if not parsed:
            continue
        instrument, num, year = parsed
        strict_ids = strict_index.get((instrument, num, year), [])
        loose_ids = loose_index.get((num, year), [])
        cid = None
        if len(strict_ids) == 1:
            cid = strict_ids[0]
        elif strict_ids:
            picked = _pick_from_candidates([by_id[i] for i in strict_ids], enrichment, instrument)
            cid = picked["canonical_id"] if picked else None
        elif len(loose_ids) == 1:
            cid = loose_ids[0]
        elif loose_ids:
            picked = _pick_from_candidates([by_id[i] for i in loose_ids], enrichment, instrument)
            cid = picked["canonical_id"] if picked else None
        if not cid:
            continue
        _apply_enrichment(by_id[cid], enrichment)
        updated += 1

    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return updated


def main():
    enrichments = parse_legislation_exports()
    ENRICHMENT_PATH.write_text(
        json.dumps(
            {
                "_schema": {
                    "source": "SYRIA.LAW saved exports",
                    "parsed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "count": len(enrichments),
                },
                "laws": enrichments,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    matched, unmatched_count, unmatched = merge_into_catalog(enrichments)
    manifest_updated = merge_into_manifest(enrichments)

    topics = Counter(e["topic"] for e in enrichments)
    print(f"Parsed {len(enrichments)} SYRIA.LAW law profiles -> {ENRICHMENT_PATH.relative_to(ROOT)}")
    for topic, count in sorted(topics.items()):
        print(f"  {topic}: {count}")
    print(f"Merged into catalog: {matched} matched, {unmatched_count} unmatched")
    print(f"Merged into ingestion_manifest: {manifest_updated} documents updated")
    if unmatched:
        print("Unmatched samples:")
        for row in unmatched[:5]:
            print(f"  - {row.get('reference')} ({row.get('topic')}): {row.get('reason')}")


if __name__ == "__main__":
    main()
