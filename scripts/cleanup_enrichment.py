import json
import os
import re

file_path = "data/article_enrichment.json"

if not os.path.exists(file_path):
    print(f"Error: {file_path} does not exist.")
    exit(1)

with open(file_path, "r", encoding="utf-8") as f:
    data = json.load(f)

# Defined Taxonomies
allowed_domains = {
    "مدني", "جزائي", "تجاري", "أحوال شخصية", "إداري",
    "دستوري", "عمل", "ضريبي", "مالي", "عسكري", "دولي", "استثمار", "عام",
    "عقاري", "أصول محاكمات"
}

allowed_sub_domains = {
    "شركات", "بيئة", "جمارك", "أجانب", "بنوك", "تأمين", "ملكية فكرية",
    "اتصالات", "صحة", "تعليم", "نقل", "زراعة", "سياحة", "بلديات", "تموين",
    "جرائم إلكترونية", "تنفيذ", "عقود", "ملكية", "موظفين"
}

# Domain mapping (maps invalid/hallucinated domain to standard domain)
domain_mapping = {
    "militar": "عسكري",
    " militar": "عسكري",
    " militar ": "عسكري",
    " militar  ": "عسكري",
    " militar   ": "عسكري",
    "تعليم": "إداري",
    "جمارك": "مالي",
    "بيئة": "إداري",
    "orporate": "تجاري",
    "اقتصاد": "تجاري",
    "اقتصادي": "تجاري",
    "زراعة": "إداري",
    "زراعي": "إداري",
    "Agricultural": "إداري",
    "gricultural": "إداري",
    "griculture": "إداري",
    " Agrarian": "إداري",
    "اتصالات": "إداري",
    "سياحة": "إداري",
    "صحة": "إداري",
    "تأمين": "تجاري",
    "أجانب": "إداري",
    "الجزائي": "جزائي",
    "الجزائي ": "جزائي",
    " الجزائي": "جزائي",
    " الجزائي ": "جزائي",
    "جنائي": "جزائي",
    "جرم": "جزائي",
    "أداري": "إداري",
    "اداري": "إداري",
    "إدارة": "إداري",
    "إدارة عامة": "إداري",
    "إدارة الدولة": "إداري",
    "إدارة حكومية": "إداري",
    "إدارة عام": "إداري",
    "إدارة دولة": "إداري",
    "إدارة إدارية": "إداري",
    "إدارة وتنظيم": "إداري",
    "إدارة محلية": "إداري",
    "civil": "مدني",
    "Civil": "مدني",
    "Civil ": "مدني",
    " Civil ": "مدني",
    "تكنولوجيا المعلومات": "إداري",
    "تكنولوجيا": "إداري",
    "تكنولوجي": "إداري",
    "أرشيفي": "إداري",
    "أرشيف": "إداري",
    "أثري": "إداري",
    "أمني": "إداري",
    "رياضة": "عام",
    "أدبي": "عام",
    "دبلوماسي": "دولي",
    "طبي": "إداري",
    "مائي": "إداري",
    "أمين": "عام",
    "cultural": "عام",
    "文化的": "عام",
    "文化艺术": "عام",
    "nieuwsverzorging": "عام",
    "Bancos": "تجاري",
    "éstatal": "إداري",
    "éstatui": "إداري",
    "judicial": "أصول محاكمات",
    "اعمال": "تجاري",
    "moguliat": "مدني",
    "forceable": "عام",
    "forgettable": "عام",
    "oksenary": "عام",
    "jejy": "عام",
    "عقود": "مدني",
    "تنفيذ": "أصول محاكمات",
    "بلديات": "إداري",
    "تموين": "تجاري",
    "ملكية": "عقاري"
}

# Sub-domain mapping (maps invalid/hallucinated subdomain to standard subdomain or None)
sub_domain_mapping = {
    "companies": "شركات",
    "Agriculture": "زراعة",
    "أgriculture": "زراعة",
    "banks": "بنوك",
    "Banques": "بنوك",
    "null": None,
    "Deals": "عقود",
    "Deals and Contracts": "عقود",
    "Deals, Contracts": "عقود",
    "contrats": "عقود",
    "comercio": "شركات",
    "empleados": "موظفين",
    "empleo": "موظفين",
    "عمال": "موظفين",
    "عاملين": "موظفين",
    "معمولين": "موظفين",
    "وظائف": "موظفين",
    "معاشات": "موظفين",
    "ضرائب زراعية": "زراعة",
    "حراج": "زراعة",
    "تعليم عالي": "تعليم",
    "مناصب ورواتب": "موظفين",
    "-mortgage": "ملكية",
    "بيع وشراء": "عقود",
    "بيع": "عقود",
    "استصناع": "عقود",
    "Medicina / صحة": "صحة",
    "تكنولوجيا": "اتصالات",
    "إجازات وترخيص": "بلديات",
    "اتحادات تجارية": "شركات",
    "صيد بري": "بيئة",
    "صيد": "بيئة",
    "إجازات السوق": "نقل",
    "_shipping": "نقل",
    "شراكات": "شركات",
    "شراكات بين القطاعين العام والخاص": "شركات",
    "جمعيات": "شركات",
    "صناعة": "شركات",
    "تعاون علمي وثقافي": "تعليم",
    "Judiciary": "تنفيذ",
    "small": None,
    "small ": None,
    " small": None,
    " small ": None,
    "small_businesses": "شركات",
    "Small Business": "شركات",
    "Small Businesses": "شركات",
    "Small business": "شركات",
    "Small businesses": "شركات",
    "Small_business": "شركات",
    "Small_businesses": "شركات",
    "small business": "شركات",
    "small businesses": "شركات",
    "small_business": "شركات",
    "small_businesses": "شركات",
    "تجارة خارجية": "شركات",
    "تصدير": "شركات",
    "استيراد": "شركات",
    "木地板": "ملكية",
    "行政部门": "موظفين",
    "行政部门管理": "موظفين",
    "行政机关": "موظفين",
    "节能减排": "بيئة",
    "inium": "ملكية",
    "استملاك": "ملكية",
    "Deall": "عقود",
    "Deals ": "عقود"
}

corrected_domains = 0
corrected_subdomains = 0
null_domains_fixed = 0

for chunk_id, article in data.items():
    # 1. Clean up domain
    domain = article.get("article_domain")
    
    if isinstance(domain, str):
        domain_clean = domain.strip()
        # Remove any leading/trailing spaces or quotes that might have slipped in
        domain_clean = re.sub(r"^['\"]+|['\"]+$", "", domain_clean).strip()
        
        if domain_clean in domain_mapping:
            target_domain = domain_mapping[domain_clean]
            
            # If the invalid domain was actually a valid subdomain, save it as the subdomain!
            if domain_clean in ["تعليم", "جمارك", "بيئة", "اتصالات", "سياحة", "صحة", "تأمين", "أجانب", "ملكية"]:
                article["article_sub_domain"] = domain_clean
                corrected_subdomains += 1
            
            article["article_domain"] = target_domain
            corrected_domains += 1
        elif domain_clean not in allowed_domains:
            # Fallback to general/default
            article["article_domain"] = "عام"
            corrected_domains += 1
        else:
            article["article_domain"] = domain_clean  # Keep valid but standardized formatting
    else:
        article["article_domain"] = "عام"
        null_domains_fixed += 1

    # 2. Clean up subdomain
    sub = article.get("article_sub_domain")
    if isinstance(sub, str):
        sub_clean = sub.strip()
        sub_clean = re.sub(r"^['\"]+|['\"]+$", "", sub_clean).strip()
        
        if sub_clean in sub_domain_mapping:
            article["article_sub_domain"] = sub_domain_mapping[sub_clean]
            corrected_subdomains += 1
        elif sub_clean not in allowed_sub_domains:
            # Fallback invalid/unknown subdomain to null
            article["article_sub_domain"] = None
            corrected_subdomains += 1
        else:
            article["article_sub_domain"] = sub_clean
    elif sub is not None:
        article["article_sub_domain"] = None
        corrected_subdomains += 1

# Save the updated data atomically
tmp_file = file_path + ".tmp"
with open(tmp_file, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
os.replace(tmp_file, file_path)

print(f"Data cleanup successful!")
print(f"  - Domains corrected/standardized: {corrected_domains}")
print(f"  - Sub-domains corrected/standardized: {corrected_subdomains}")
print(f"  - Null/Invalid domains fixed to 'عام': {null_domains_fixed}")
print(f"All records in {file_path} are now 100% compliant with the taxonomy.")
