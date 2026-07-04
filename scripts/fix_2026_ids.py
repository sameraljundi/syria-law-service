#!/usr/bin/env python3
"""
scripts/fix_2026_ids.py  v2
Fixes hex MongoDB canonical_ids on 2026 entries.
Correctly extracts law_number from title patterns like:
  "قرار رقم /11/..."  "قرار رقم 16 ..."  "القرار رقم /2/..."

    python3 scripts/fix_2026_ids.py           # dry-run
    python3 scripts/fix_2026_ids.py --write   # apply + delete old Qdrant points + re-ingest
"""
from __future__ import annotations
import json, re, sys, shutil, os
from pathlib import Path

MASTER = Path("data/legislation_master.json")
BACKUP = Path("data/legislation_master.fix2026_backup.json")
WRITE  = "--write" in sys.argv
HEX_RE = re.compile(r"^[0-9a-f]{24}$")

DOMAIN_SIGNALS = {
    "tax":             ["الضريبة","ضريبة","ضريبي","الضرائب","ضرائب","الجمارك","جمارك","جمركي","رسم الطابع","ضريبة الدخل"],
    "criminal":        ["عقوبات","جزائي","جنائي","الجرائم","المخدرات","غسل الأموال","الإرهاب"],
    "civil":           ["القانون المدني","العقود","الملكية العقارية","المسؤولية المدنية","البينات","الإيجار"],
    "labor":           ["قانون العمل","العمال","الأجور","الضمان الاجتماعي","التأمينات الاجتماعية","التشغيل"],
    "commercial":      ["القانون التجاري","الشركات","الإفلاس","الاستيراد","التصدير","الصناعة"],
    "investment":      ["الاستثمار","هيئة الاستثمار","المناطق الحرة","تنمية اقتصادية"],
    "personal_status": ["الأحوال الشخصية","الزواج","الطلاق","الإرث","الوصاية","النفقة","الوقف"],
    "financial":       ["المصارف","البنوك","السياسة النقدية","شركات التأمين","الائتمان","مصرف سوريا المركزي"],
    "infrastructure":  ["التخطيط العمراني","الإسكان","قانون البناء","الطرق","المياه","الكهرباء","حماية البيئة"],
    "constitutional":  ["الدستور","الانتخابات","الحقوق والحريات","مجلس الشعب","السلطة التشريعية"],
}
TYPE_MAP = {"قانون":"LAW","مرسوم تشريعي":"DECREE","مرسوم":"DECREE","قرار":"ORDER","نظام":"REG"}

# Number extraction patterns — ordered most-specific first
NUM_PATTERNS = [
    re.compile(r'رقم\s*/\s*(\d+)\s*/'),        # رقم /11/
    re.compile(r'رقم\s*\(\s*(\d+)\s*\)'),       # رقم (11)
    re.compile(r'رقم\s+(\d+)'),                 # رقم 11
    re.compile(r'/(\d+)/'),                     # /11/  bare
    re.compile(r'\b(\d+)\b'),                   # any standalone number (last resort)
]

def extract_num(title: str, raw_num) -> str:
    # Use existing law_number if it's already a real number (not 0 or empty)
    if raw_num and str(raw_num).strip() not in ("", "0"):
        return re.sub(r'\D', '', str(raw_num))
    for pat in NUM_PATTERNS:
        m = pat.search(title or "")
        if m:
            return m.group(1)
    return ""

def slugify(text: str) -> str:
    text = re.sub(r'[^\w\s\u0600-\u06FF]', '', text or '').strip()
    return re.sub(r'\s+', '_', text)[:45].upper()

def detect_domain(text: str) -> str:
    for domain, signals in DOMAIN_SIGNALS.items():
        if any(s in text for s in signals):
            return domain
    return "administrative"

def make_id(doc: dict) -> str:
    title = doc.get("title_ar", "")
    num   = extract_num(title, doc.get("law_number"))
    year  = str(doc.get("year") or "2026")
    # Kind
    kind = "ORDER"
    for k, v in TYPE_MAP.items():
        if k in title:
            kind = v
            break
    # Slug: strip ministry prefix, then strip "قرار رقم /N/"
    slug_src = re.sub(r'^[^:：]+[:：]\s*', '', title).strip()
    slug_src = re.sub(r'^(القانون|المرسوم التشريعي|المرسوم|قانون|مرسوم|قرار)\s*رقم\s*[/\\(]?\s*\d+\s*[/\\)]?\s*', '', slug_src).strip()
    slug_src = re.sub(r'^(القانون|المرسوم التشريعي|المرسوم|قانون|مرسوم|قرار)\s*', '', slug_src).strip()
    slug = slugify(slug_src) or f"DOC{num or 'X'}"
    num_part = num if num else "X"
    return f"SYR_{kind}_{num_part}_{year}_{slug}"

# ── load ──────────────────────────────────────────────────────────────────────
with open(MASTER, encoding="utf-8") as f:
    master = json.load(f)
is_list  = isinstance(master, list)
root_key = next((k for k in ("documents","laws","items") if isinstance(master,dict) and k in master), None)
docs = master if is_list else (master[root_key] if root_key else [])
if isinstance(docs, dict): docs = list(docs.values())
print(f"✓ Loaded {len(docs)} documents")

hex_docs = [d for d in docs if HEX_RE.match(str(d.get("canonical_id","")))]
print(f"  Hex-ID docs: {len(hex_docs)}")

all_ids = {d.get("canonical_id") for d in docs}
old_to_new: dict[str,str] = {}
domain_fixed = num_fixed = 0

for doc in hex_docs:
    old_id = doc["canonical_id"]

    # Fix law_number in doc too
    title = doc.get("title_ar","")
    num = extract_num(title, doc.get("law_number"))
    if num and str(doc.get("law_number","")) in ("","0",None):
        doc["law_number"] = num
        num_fixed += 1

    new_id = base = make_id(doc)
    n = 2
    while new_id in all_ids and new_id != old_id:
        new_id = f"{base}_{n}"; n += 1

    old_to_new[old_id] = new_id
    all_ids.discard(old_id); all_ids.add(new_id)

    # Fix domain if still general/administrative with no signals
    text = title + " " + (doc.get("summary_ar") or "")
    if doc.get("domain") in ("general", "administrative", None, ""):
        detected = detect_domain(text)
        if detected != doc.get("domain"):
            doc["domain"] = detected
            domain_fixed += 1

    # Rebuild query_aliases
    aliases = set(doc.get("query_aliases") or [])
    if title:
        aliases.add(title)
        no_min = re.sub(r'^[^:：]+[:：]\s*', '', title).strip()
        if len(no_min) >= 5: aliases.add(no_min)
        inner = re.sub(
            r'^(القانون|المرسوم|قانون|مرسوم|قرار)\s*رقم\s*[/\\(]?\s*\d+\s*[/\\)]?\s*',
            '', no_min).strip()
        if len(inner) >= 5: aliases.add(inner)
    if num and doc.get("year"):
        aliases.add(f"{num}/{doc['year']}")
    doc["query_aliases"] = sorted(a for a in aliases if len(a.strip()) >= 3)
    doc["canonical_id"]  = new_id

print(f"\n📊 IDs renamed:     {len(old_to_new)}")
print(f"   law_number fixed: {num_fixed}")
print(f"   domain fixed:     {domain_fixed}")
print(f"\n   Sample IDs:")
for old, new in list(old_to_new.items())[:8]:
    print(f"   {old[:24]} → {new}")

if WRITE:
    shutil.copy(MASTER, BACKUP)
    print(f"\n✓ Backup → {BACKUP}")
    out = docs if is_list else {**master, (root_key or "documents"): docs}
    with open(MASTER, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"✓ Written → {MASTER}")

    # Delete old hex-ID Qdrant points
    old_ids_list = list(old_to_new.keys())
    print(f"\n🗑  Deleting {len(old_ids_list)} old hex-ID Qdrant points...")
    delete_cmd = (
        f"docker compose --profile ingest run --rm ingestion python3 -c \""
        f"from qdrant_client import QdrantClient;"
        f"from qdrant_client.models import Filter,FieldCondition,MatchAny;"
        f"q=QdrantClient('http://qdrant:6333');"
        f"q.delete('sovereign_legal_nodes',"
        f"points_selector=Filter(must=[FieldCondition(key='document_id',"
        f"match=MatchAny(any={old_ids_list!r}))]));"
        f"print('Deleted OK')\""
    )
    os.system(delete_cmd)

    print(f"\n🚀 Re-ingesting with corrected IDs...")
    os.system(
        "docker compose --profile ingest run --rm ingestion "
        "python /app/ingestion/etl_pipeline.py "
        "--manifest /app/data/legislation_master.json --incremental"
    )
else:
    print(f"\n⚠  DRY RUN — add --write to apply")
