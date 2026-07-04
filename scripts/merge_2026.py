import json, sys, re, os, hashlib

MASTER   = "data/legislation_master.json"
RAW_2026 = "data/raw/Syria_law_Parlimant_1920-2024_ar/results-2026.json"
BACKUP   = "data/legislation_master.backup.json"

# ── helpers ──────────────────────────────────────────────────────────────────
def slugify(text: str) -> str:
    text = re.sub(r'[^\w\s]', '', text or '').strip()
    return re.sub(r'\s+', '_', text)[:60].upper()

def make_canonical_id(doc: dict, idx: int) -> str:
    """Generate canonical_id from law number, year, and title."""
    num  = doc.get("law_number") or doc.get("number") or doc.get("رقم_القانون") or ""
    year = doc.get("year") or doc.get("سنة") or "2026"
    kind = doc.get("type") or doc.get("نوع") or "LAW"
    kind_map = {"قانون":"LAW","مرسوم":"DECREE","مرسوم تشريعي":"DECREE","قرار":"ORDER"}
    kind_slug = kind_map.get(str(kind).strip(), "LAW")
    title = doc.get("title_ar") or doc.get("title") or doc.get("عنوان") or ""
    slug  = slugify(title)[:40] or f"DOC{idx}"
    num_s = re.sub(r'\D','', str(num)) if num else f"{idx:04d}"
    return f"SYR_{kind_slug}_{num_s}_{year}_{slug}"

def normalize_doc(raw: dict, idx: int) -> dict:
    """Map raw parliament fields → legislation_master schema."""
    # Try common Arabic and English field names
    def g(*keys):
        for k in keys:
            v = raw.get(k)
            if v not in (None, "", [], {}):
                return v
        return None

    title_ar = g("title_ar","title","عنوان","العنوان","title_arabic")
    num      = g("law_number","number","رقم","رقم_القانون","num")
    year     = g("year","سنة","السنة","year_hijri")
    domain   = g("domain","مجال","category","تصنيف") or "general"
    status   = g("status","الحالة","حالة") or "in_force"
    text_ar  = g("text_ar","text","نص","النص","content")
    summary  = g("summary_ar","summary","ملخص","وصف")
    keywords = g("keywords","كلمات_مفتاحية","tags") or []
    file_ar  = g("file_ar","file","ملف","path")

    canonical_id = g("canonical_id","id","معرف") or make_canonical_id(raw, idx)

    doc = {
        "canonical_id": canonical_id,
        "title_ar":     title_ar or f"قانون {num} لعام {year}",
        "title_en":     g("title_en","title_english"),
        "law_number":   str(num) if num else None,
        "year":         int(re.sub(r'\D','',str(year))) if year else 2026,
        "domain":       domain,
        "status":       status,
        "effective_date": g("effective_date","تاريخ_النفاذ","date"),
        "last_updated": g("last_updated","تاريخ_التحديث"),
        "keywords":     keywords if isinstance(keywords, list) else [keywords],
        "summary_ar":   summary,
        "query_aliases": [],
    }

    # Auto-build query_aliases from title + law ref
    aliases = set()
    if title_ar:
        aliases.add(title_ar)
        stripped = re.sub(
            r'^(القانون|المرسوم التشريعي|المرسوم|قانون|مرسوم)\s*\d+\s*لعام\s*\d+\s*',
            '', title_ar
        ).strip()
        if len(stripped) >= 4:
            aliases.add(stripped)
    if num and year:
        aliases.add(f"{num}/{year}")
        aliases.add(f"قانون {num}/{year}")
        aliases.add(f"مرسوم {num}/{year}")
    for kw in doc["keywords"]:
        if isinstance(kw, str) and len(kw) >= 4:
            aliases.add(kw)
    doc["query_aliases"] = sorted(aliases)

    if file_ar:
        doc["files"] = {"ar": file_ar}
    elif text_ar and len(text_ar) > 100:
        # Inline text — will be used by ETL directly
        doc["_inline_text_ar"] = text_ar

    # Remove None values for clean JSON
    return {k: v for k, v in doc.items() if v is not None}

# ── main ─────────────────────────────────────────────────────────────────────
WRITE = "--write" in sys.argv

with open(MASTER, encoding="utf-8") as f:
    master = json.load(f)

is_list = isinstance(master, list)
root_key = None
if is_list:
    docs = master
else:
    root_key = next((k for k in ("documents","laws","items") if k in master), None)
    docs = master[root_key] if root_key else []
    if isinstance(docs, dict):
        docs = list(docs.values())

existing_ids = {d.get("canonical_id") for d in docs}
print(f"✓ Master loaded: {len(docs)} documents")

with open(RAW_2026, encoding="utf-8") as f:
    raw = json.load(f)

if isinstance(raw, list):
    raw_docs = raw
elif isinstance(raw, dict):
    raw_docs = (raw.get("results") or raw.get("documents") or
                raw.get("laws") or raw.get("items") or list(raw.values()))
    if isinstance(raw_docs, dict):
        raw_docs = list(raw_docs.values())

print(f"✓ 2026 raw:    {len(raw_docs)} entries")
print(f"\n--- Sample raw keys: {list(raw_docs[0].keys()) if raw_docs else 'EMPTY'}")

new_docs   = []
skipped    = []
collisions = []

for i, raw_doc in enumerate(raw_docs):
    nd = normalize_doc(raw_doc, i)
    cid = nd["canonical_id"]
    if cid in existing_ids:
        collisions.append(cid)
    else:
        new_docs.append(nd)
        existing_ids.add(cid)

print(f"\n📊 Results:")
print(f"   New to add:    {len(new_docs)}")
print(f"   Already exist: {len(collisions)}")
print(f"   Total after:   {len(docs) + len(new_docs)}")

if new_docs:
    print(f"\n--- First 3 new entries:")
    for d in new_docs[:3]:
        print(f"   {d['canonical_id']} | {d.get('title_ar','')[:50]} | domain={d.get('domain')} | year={d.get('year')}")

if WRITE:
    # Backup first
    import shutil
    shutil.copy(MASTER, BACKUP)
    print(f"\n✓ Backup saved → {BACKUP}")

    all_docs = docs + new_docs
    if is_list:
        out = all_docs
    else:
        master[root_key or "documents"] = all_docs
        out = master

    with open(MASTER, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"✓ Written {len(new_docs)} new laws → {MASTER}")
    print(f"\nNext step: re-ingest with --incremental")
else:
    print(f"\n⚠  DRY RUN — no changes written.")
    print(f"   Run with --write to apply: python3 merge_2026.py --write")
