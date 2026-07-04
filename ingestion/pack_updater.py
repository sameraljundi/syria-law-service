import json
import re
from pathlib import Path
from ingestion.law_text import read_file, resolve_source, _strip_html, _strip_rtf

DECREE_CATEGORIZATION_RULES = {
    "APPOINTMENT": [
        r"تعيين", r"تكليف", r"إعفاء", r"نقل", r"ندب", r"إنهاء خدمة", r"قبول استقالة", r"إحالة.*التقاعد", r"تسمية.*مديراً", r"تسمية.*معاوناً", r"تسمية.*وزيراً", r"تسمية.*رئيساً"
    ],
    "INVESTMENT_LAWS": [
        r"استثمار", r"تشجيع الاستثمار", r"منطقة حرة", r"المناطق الحرة"
    ],
    "TAXATION_LAW": [
        r"رسم", r"رسوم", r"ضريبة", r"ضرائب", r"إعفاء ضريبي", r"رسم مالي"
    ],
    "FINANCE": [
        r"مصرف", r"مصارف", r"نقد", r"نقدي", r"تمويل", r"قرض", r"قروض", r"موازنة", r"سندات", r"صكوك", r"مالية الدولة", r"ذهب", r"معادن ثمينة"
    ],
    "COURT_SYSTEM": [
        r"مجلس القضاء", r"محكمة", r"محاكم", r"قاضي", r"قضاة", r"قضائي", r"عدلية"
    ],
    "PROPERTY_LAW": [
        r"عقار", r"عقارات", r"ملك", r"ملكية", r"استملاك", r"طابو", r"شراء عقار", r"إفراز"
    ],
    "HLP": [
        r"سكن", r"إسكان", r"تنظيم.*عمران", r"مخطط.*تنظيمي", r"إيجار", r"مستأجر", r"تطوير عقاري"
    ],
    "EMPLOYMENT_LAW": [
        r"عاملين في الدولة", r"قانون العاملين", r"وظيفة عامة", r"موظف", r"أجور", r"رواتب", r"تعويضات العاملين"
    ],
    "COMMERCIAL_LAW": [
        r"تجارة", r"تجاري", r"غرفة تجارة", r"سجل تجاري", r"أسواق", r"تموين", r"استيراد", r"تصدير"
    ],
    "COMPANY_LAW": [
        r"شركة", r"شركات", r"تأسيس شركة", r"مساهمة"
    ],
    "CRIMINAL_LAW": [
        r"عقوبات", r"جرائم", r"جرم", r"جزائي", r"عفو عام", r"مكافحة"
    ],
    "INTELLECTUAL_PROPERTY_LAW": [
        r"براءة اختراع", r"علامة تجارية", r"ملكية فكرية", r"مؤلف"
    ],
    "INSURANCE_LAW": [
        r"تأمين", r"ضمان صحي"
    ],
    "PUBLIC_PROCUREMENT_LAW": [
        r"مناقصة", r"مزايدة", r"عقود الجهات العامة", r"نظام العقود"
    ],
    "TRANSPORT_LAW": [
        r"نقل", r"مرور", r"طيران", r"مرفأ", r"مرافئ", r"سكة حديد"
    ],
    "NATIONALITY_LAW": [
        r"جنسية", r"أجانب", r"إقامة", r"أحوال مدنية"
    ],
    "FAMILY_LAW": [
        r"أحوال شخصية", r"زواج", r"طلاق", r"إرث", r"وصية", r"حضانة"
    ]
}

def clean_decree_title(title):
    title = re.sub(r"^[^:]+:\s*(?:قرار|القرار|المرسوم|مرسوم|قانون|القانون)\s+(?:رقم\s+)?/?\d+/?\s*", "", title)
    return title.strip()

def get_document_text(doc: dict) -> str:
    """Read the first 500 characters of the document text for appointment checking."""
    text = ""
    files = doc.get("files", {})
    ar_file = files.get("ar")
    if not ar_file:
        return ""
        
    resolved = resolve_source(ar_file)
    if resolved:
        try:
            raw = read_file(resolved)
            if resolved.endswith(".rtf"):
                raw = _strip_rtf(raw)
            elif resolved.endswith(".html"):
                raw = _strip_html(raw)
            text = raw[:500]
        except Exception:
            pass
    return text

def update_packs_with_new_docs(new_docs: list[dict]):
    packs_path = Path("data/thematic/packs.json")
    cache_path = Path("data/thematic/_routing_index.json")
    
    if not packs_path.exists():
        print(f">>> [PACKS] packs.json not found at {packs_path}")
        return

    try:
        with open(packs_path, "r", encoding="utf-8") as f:
            packs_data = json.load(f)
    except Exception as e:
        print(f">>> [PACKS] Failed to load packs.json: {e}")
        return

    packs_map = {pack["_meta"]["issue_area"]: pack for pack in packs_data["packs"]}
    existing_ids = {entry["canonical_id"] for pack in packs_data["packs"] for entry in pack["entries"]}
    
    number_re = re.compile(r"(?:قرار|القرار|المرسوم|مرسوم|قانون|القانون)\s+(?:رقم\s+)?(?:/)?(\d+)(?:/)?", re.I)
    added_count = 0

    for doc in new_docs:
        cid = doc["canonical_id"]
        if cid in existing_ids:
            continue

        title_ar = doc.get("title_ar", "")
        
        # We only auto-categorize if it looks like an official instrument/decree/law
        if not title_ar:
            continue

        # Skip appointments
        is_appointment = False
        text_preview = None
        for pattern in DECREE_CATEGORIZATION_RULES["APPOINTMENT"]:
            if re.search(pattern, title_ar):
                is_appointment = True
                break
            # Lazy load text if needed
            if text_preview is None:
                text_preview = get_document_text(doc)
            if text_preview and re.search(pattern, text_preview):
                is_appointment = True
                break
                
        if is_appointment:
            continue

        # Find target pack
        matched_area = None
        for area, patterns in DECREE_CATEGORIZATION_RULES.items():
            if area == "APPOINTMENT":
                continue
            pattern = "|".join(patterns)
            if re.search(pattern, title_ar):
                matched_area = area
                break

        if matched_area and matched_area in packs_map:
            pack = packs_map[matched_area]
            
            # Extract date/year
            date_str = doc.get("promulgation_date") or doc.get("effective_date") or "2026"
            year = date_str[:4]
            num_match = number_re.search(title_ar)
            num_str = num_match.group(1) if num_match else ""

            # Detect type for aliases
            doc_type = "Decree"
            if "قانون" in title_ar:
                doc_type = "Law"
            elif "قرار" in title_ar:
                doc_type = "Decision"

            aliases = []
            if num_str:
                aliases.extend([
                    f"{doc_type} {num_str}/{year}",
                    f"{doc_type} {num_str} of {year}",
                    f"قرار {num_str} لعام {year}" if doc_type == "Decision" else f"قانون {num_str} لعام {year}",
                    f"القرار رقم {num_str} لعام {year}" if doc_type == "Decision" else f"القانون رقم {num_str} لعام {year}"
                ])
            else:
                aliases.append(f"{doc_type} of {year}")

            cleaned = clean_decree_title(title_ar)
            entry = {
                "canonical_id": cid,
                "subtopic": f"{doc_type} {num_str}/{year} - {cleaned}" if num_str else cleaned,
                "thematic_tags": [matched_area.lower()],
                "summary_en": f"Official {doc_type.lower()}: {cleaned}",
                "query_aliases": aliases,
                "summary_ar": title_ar
            }
            pack["entries"].append(entry)
            added_count += 1

    if added_count > 0:
        try:
            with open(packs_path, "w", encoding="utf-8") as f:
                json.dump(packs_data, f, ensure_ascii=False, indent=2)
            print(f">>> [PACKS] Successfully added {added_count} new document(s) to packs.json")
            
            # Invalidate cache
            if cache_path.exists():
                cache_path.unlink()
                print(f">>> [PACKS] Invalidated routing index cache: {cache_path}")
        except Exception as e:
            print(f">>> [PACKS] Failed to save packs.json: {e}")
