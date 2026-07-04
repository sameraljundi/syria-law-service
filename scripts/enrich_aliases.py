#!/usr/bin/env python3
"""
scripts/enrich_aliases.py  v4
Force-rechecks ALL domains (not just general/?) using word-boundary matching.

    python3 scripts/enrich_aliases.py              # dry-run
    python3 scripts/enrich_aliases.py --write
    python3 scripts/enrich_aliases.py --write --re-ingest
"""
from __future__ import annotations
import json, re, sys, shutil, os
from pathlib import Path
from collections import Counter

MASTER = Path("data/legislation_master.json")
BACKUP = Path("data/legislation_master.aliases_backup.json")
WRITE  = "--write"     in sys.argv
INGEST = "--re-ingest" in sys.argv

DOMAIN_SIGNALS: dict[str, list[str]] = {
    "tax": [
        "الضريبة", "ضريبة", "ضريبي", "ضريبية", "ضرائب", "الضرائب",
        "التهرب الضريبي", "تهرب ضريبي",
        "الجمارك", "جمارك", "جمركي", "جمركية",
        "رسم الطابع", "الرسوم الجمركية",
        "ضريبة الدخل", "ضريبة الأرباح", "ضريبة القيمة المضافة",
        "إيرادات الدولة", "المكس",
    ],
    "criminal": [
        "عقوبات", "قانون العقوبات",
        "جزائي", "جزائية",
        "جنائي", "جنائية",
        "الجرائم", "جرائم",
        "المخدرات", "مخدرات",
        "غسل الأموال", "تبييض الأموال",
        "الإرهاب", "احتيال", "تزوير",
    ],
    "civil": [
        "القانون المدني", "المدني",
        "العقود", "الالتزامات",
        "حق الملكية", "الملكية العقارية",
        "المسؤولية المدنية", "التعويض المدني",
        "البينات", "الإثبات",
        "الإيجار", "الرهن", "التأمينات العينية",
    ],
    "labor": [
        "قانون العمل",
        "العمال", "العامل",
        "الأجور", "الرواتب",
        "النقابات", "نقابة",
        "الضمان الاجتماعي", "التأمينات الاجتماعية",
        "التشغيل", "العمالة", "التوظيف",
    ],
    "commercial": [
        "القانون التجاري", "التجاري",
        "الشركات",
        "الإفلاس",
        "الاستيراد", "التصدير",
        "الصناعة", "الصناعية",
        "الأوراق المالية", "البورصة",
        "الوكالة التجارية",
    ],
    "investment": [
        "الاستثمار", "استثمار",
        "المستثمرين",
        "هيئة الاستثمار",
        "المناطق الحرة", "المنطقة الحرة",
        "تنمية اقتصادية",
    ],
    "personal_status": [
        "الأحوال الشخصية", "أحوال شخصية",
        "الزواج", "الطلاق", "الخلع",
        "الإرث", "الميراث", "التركة",
        "الوصاية", "النفقة", "الحضانة",
        "الوقف",
        "قانون الأسرة",
    ],
    "administrative": [
        "القانون الإداري",
        "مجلس الوزراء",
        "التراخيص", "الترخيص",
        "التنظيم الإداري",
        "المرسوم التنظيمي",
        "إحداث وزارة", "تشكيل وزارة",
    ],
    "constitutional": [
        "الدستور", "الدستوري",
        "الانتخابات", "قانون الانتخاب",
        "الحقوق والحريات",
        "مجلس الشعب",
        "السلطة التشريعية", "السلطة التنفيذية",
    ],
    "infrastructure": [
        "التخطيط العمراني", "العمران",
        "الإسكان",
        "قانون البناء",
        "الطرق", "النقل",
        "المياه", "الكهرباء",
        "حماية البيئة",
    ],
    "financial": [
        "المصارف", "المصرف",
        "البنوك",
        "السياسة النقدية", "النقد",
        "شركات التأمين", "التأمين",
        "الائتمان", "القروض",
        "مصرف سوريا المركزي",
    ],
    "intellectual_property": [
        "الملكية الفكرية",
        "براءات الاختراع", "براءة اختراع",
        "حقوق المؤلف", "حق المؤلف",
        "العلامات التجارية",
        "حقوق النشر",
    ],
}

FALLBACK_SIGNALS: dict[str, list[str]] = {
    "administrative": ["قرار", "تشكيل", "تعيين", "لجنة", "هيئة", "إحداث", "تحديد", "منح"],
    "commercial":     ["منتج", "سوق", "رخصة", "توزيع", "وكالة"],
    "infrastructure": ["مشروع", "تأهيل", "صيانة", "إنشاء"],
    "financial":      ["موازنة", "اعتماد مالي", "مالية الدولة"],
    "labor":          ["موظف", "موظفين", "مستخدم", "سلم الرواتب"],
}

def _match(text: str, phrases: list[str]) -> int:
    count = 0
    for phrase in phrases:
        pattern = r'(?<![ء-ي\w])' + re.escape(phrase) + r'(?![ء-ي\w])'
        if re.search(pattern, text):
            count += 1
    return count

def detect_domain_forced(doc: dict) -> str:
    """Always re-score domain from scratch — ignores existing value."""
    text = " ".join(filter(None, [
        doc.get("title_ar", ""),
        doc.get("title_en", ""),
        doc.get("summary_ar", ""),
        " ".join(doc.get("keywords") or []),
    ]))

    scores = {d: _match(text, phrases) for d, phrases in DOMAIN_SIGNALS.items()}
    best_score = max(scores.values())
    if best_score > 0:
        return max(scores, key=scores.__getitem__)

    fb = {d: _match(text, phrases) for d, phrases in FALLBACK_SIGNALS.items()}
    fb_best = max(fb.values())
    if fb_best > 0:
        return max(fb, key=fb.__getitem__)

    issuer = (doc.get("issuing_authority") or "").lower()
    if any(w in issuer for w in ["وزارة", "ministry", "محكمة", "court"]):
        return "administrative"

    cid = str(doc.get("canonical_id") or "")
    if "ORDER" in cid or "DECREE" in cid:
        return "administrative"

    return "general"

def build_aliases(doc: dict) -> list[str]:
    existing = set(doc.get("query_aliases") or [])
    title_ar = doc.get("title_ar", "")
    title_en = doc.get("title_en", "")
    num  = str(doc.get("law_number") or "").strip()
    year = str(doc.get("year") or "").strip()
    if title_ar:
        existing.add(title_ar)
        stripped = re.sub(
            r"^(القانون|المرسوم التشريعي|المرسوم|قانون|مرسوم|قرار)\s*\d*\s*(لعام\s*\d{4})?\s*",
            "", title_ar).strip()
        if len(stripped) >= 4: existing.add(stripped)
        no_min = re.sub(r"^[^:：]+[:：]\s*", "", title_ar).strip()
        if len(no_min) >= 5 and no_min != title_ar:
            existing.add(no_min)
            inner = re.sub(
                r"^(القانون|المرسوم|قانون|مرسوم|قرار)\s*رقم\s*[/\\]?\s*\d+[/\\]?\s*",
                "", no_min).strip()
            if len(inner) >= 5: existing.add(inner)
    if title_en:
        existing.add(title_en)
        en_s = re.sub(r"^(law|legislative decree|decree|order)\s*\d+\s*(of\s*\d{4})?\s*",
                      "", title_en, flags=re.IGNORECASE).strip()
        if len(en_s) >= 4: existing.add(en_s)
    if num and year:
        for t in ["{}/{}", "قانون {}/{}", "مرسوم {}/{}", "law {}/{}", "decree {}/{}"]:
            existing.add(t.format(num, year))
    for kw in (doc.get("keywords") or []):
        if isinstance(kw, str) and len(kw) >= 4:
            existing.add(kw)
    return sorted(a for a in existing if a and len(a.strip()) >= 3)


# ── main ──────────────────────────────────────────────────────────────────────
with open(MASTER, encoding="utf-8") as f:
    master = json.load(f)

is_list  = isinstance(master, list)
root_key = next((k for k in ("documents","laws","items") if isinstance(master,dict) and k in master), None)
docs = master if is_list else (master[root_key] if root_key else [])
if isinstance(docs, dict): docs = list(docs.values())
print(f"✓ Loaded {len(docs)} documents")

old_dc = Counter(d.get("domain","?") for d in docs)
alias_delta = domain_changed = 0

for doc in docs:
    new_al = build_aliases(doc)
    alias_delta += len(new_al) - len(doc.get("query_aliases") or [])
    doc["query_aliases"] = new_al
    new_domain = detect_domain_forced(doc)
    if doc.get("domain") != new_domain:
        domain_changed += 1
    doc["domain"] = new_domain

new_dc = Counter(d.get("domain","?") for d in docs)

print(f"\n📊 alias entries delta:  {alias_delta:+d}")
print(f"   domain values changed: {domain_changed}")
print(f"\n   {'Domain':<25} {'Before':>7}  {'After':>7}")
print(f"   {'-'*42}")
all_domains = sorted(set(old_dc) | set(new_dc))
for d in sorted(all_domains, key=lambda x: -new_dc.get(x,0)):
    bar = "█" * (new_dc.get(d,0) // 30)
    print(f"   {d:<25} {old_dc.get(d,0):>7}  {new_dc.get(d,0):>7}  {bar}")

if WRITE:
    shutil.copy(MASTER, BACKUP)
    print(f"\n✓ Backup → {BACKUP}")
    out = docs if is_list else {**master, (root_key or "documents"): docs}
    with open(MASTER, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"✓ Written → {MASTER}")
    if INGEST:
        print("\n🚀 Triggering incremental ingest inside Docker...")
        ret = os.system(
        "docker compose --profile ingest run --rm ingestion "
        "python /app/ingestion/etl_pipeline.py "
        "--manifest /app/data/legislation_master.json --incremental"
    )

        if ret != 0:
            print("\n⚠  Docker ingest failed. Run manually:")
            print("   docker compose exec backend python3 ingestion/etl_pipeline.py "
                  "--manifest data/legislation_master.json --incremental")
else:
    print(f"\n⚠  DRY RUN — no changes written.")
    print(f"   python3 scripts/enrich_aliases.py --write")
    print(f"   python3 scripts/enrich_aliases.py --write --re-ingest")
