"""Additional golden journey cases — imported by tests/test_query_journey.py to reach 100+."""
from __future__ import annotations

_EXTRA = [
    # CAT 10 — Tax depth
    ("CAT 10 — Tax depth", "vat_scope_ar", "ما نطاق ضريبة القيمة المضافة في سوريا؟", {"session": "cat10", "expect_intent": "tax_query"}),
    ("CAT 10 — Tax depth", "income_tax_brackets", "What are income tax brackets under Syrian law?", {"session": "cat10", "expect_intent": "tax_query"}),
    ("CAT 10 — Tax depth", "tax_evasion_penalty_en", "What is the penalty for tax evasion under Law 25/2003?", {"session": "cat10", "expect_intent": "tax_query", "expect_retrieval_id": "SYR_LAW_25_2003"}),
    ("CAT 10 — Tax depth", "customs_duty_ar", "ما هي الرسوم الجمركية على الواردات؟", {"session": "cat10"}),
    ("CAT 10 — Tax depth", "withholding_tax", "Does Syria impose withholding tax on foreign contractors?", {"session": "cat10"}),
    # CAT 11 — Labor
    ("CAT 11 — Labor", "annual_leave_ar", "ما مدة الإجازة السنوية للعامل؟", {"session": "cat11"}),
    ("CAT 11 — Labor", "overtime_rules", "What are overtime pay rules for Syrian workers?", {"session": "cat11"}),
    ("CAT 11 — Labor", "union_rights", "Are trade unions permitted under Syrian labor law?", {"session": "cat11"}),
    ("CAT 11 — Labor", "end_service_benefit", "How is end-of-service benefit calculated in Syria?", {"session": "cat11"}),
    ("CAT 11 — Labor", "work_permit_foreign", "Do foreign workers need work permits in Syria?", {"session": "cat11"}),
    # CAT 12 — Property
    ("CAT 12 — Property", "lease_registration", "Must commercial leases be registered in Syria?", {"session": "cat12"}),
    ("CAT 12 — Property", "expropriation_ar", "ما ضمانات نزع الملكية للمنفعة العامة؟", {"session": "cat12"}),
    ("CAT 12 — Property", "mortgage_law", "Can property be mortgaged under Syrian civil law?", {"session": "cat12"}),
    ("CAT 12 — Property", "inheritance_property", "How is inherited real estate divided among heirs?", {"session": "cat12"}),
    # CAT 13 — Criminal / penal
    ("CAT 13 — Criminal", "bribery_penalty", "What is the penalty for bribery of public officials?", {"session": "cat13"}),
    ("CAT 13 — Criminal", "money_laundering_ar", "ما عقوبة غسل الأموال؟", {"session": "cat13"}),
    ("CAT 13 — Criminal", "prescription_criminal", "What is the limitation period for criminal offenses?", {"session": "cat13"}),
    # CAT 14 — Investment law depth
    ("CAT 14 — Investment depth", "inv18_guarantees", "What guarantees does Investment Law 18/2021 provide?", {"session": "cat14", "expect_retrieval_id": "SYR_LAW_18"}),
    ("CAT 14 — Investment depth", "free_zone_decree", "What benefits apply in Syrian free economic zones?", {"session": "cat14"}),
    ("CAT 14 — Investment depth", "profit_repatriation_ar", "هل يجوز للمستثمر تحويل الأرباح إلى الخارج؟", {"session": "cat14"}),
    ("CAT 14 — Investment depth", "ppp_law_5", "What does PPP Law 5/2016 regulate?", {"session": "cat14"}),
    # CAT 15 — Commercial / companies
    ("CAT 15 — Commercial", "llc_minimum_capital", "What is minimum capital for an LLC in Syria?", {"session": "cat15"}),
    ("CAT 15 — Commercial", "jsc_board", "How is a joint-stock company board structured?", {"session": "cat15"}),
    ("CAT 15 — Commercial", "merger_companies_ar", "ما إجراءات دمج شركتين؟", {"session": "cat15"}),
    ("CAT 15 — Commercial", "bankruptcy_syria", "Is there a bankruptcy framework in Syrian law?", {"session": "cat15"}),
    # CAT 16 — Banking / financial
    ("CAT 16 — Banking", "cbs_role", "What is the role of the Central Bank of Syria?", {"session": "cat16"}),
    ("CAT 16 — Banking", "foreign_exchange_controls", "Are there foreign exchange controls in Syria?", {"session": "cat16"}),
    ("CAT 16 — Banking", "microfinance_decree", "How are microfinance institutions licensed?", {"session": "cat16"}),
    # CAT 17 — Administrative
    ("CAT 17 — Administrative", "local_admin_15", "What powers do local councils have under Law 15/2021?", {"session": "cat17"}),
    ("CAT 17 — Administrative", "public_tender_ar", "ما قواعد المناقصات الحكومية؟", {"session": "cat17"}),
    ("CAT 17 — Administrative", "freedom_info", "Is there a freedom of information law in Syria?", {"session": "cat17"}),
    # CAT 18 — Arbitration / disputes
    ("CAT 18 — Disputes", "arbitration_law_4", "Is arbitration recognized under Syrian Law 4/2008?", {"session": "cat18"}),
    ("CAT 18 — Disputes", "commercial_court", "Which court hears commercial disputes?", {"session": "cat18"}),
    ("CAT 18 — Disputes", "enforcement_foreign_award", "Can foreign arbitral awards be enforced in Syria?", {"session": "cat18"}),
    # CAT 19 — Sector guides (English)
    ("CAT 19 — Sector guides EN", "healthcare_license", "How to obtain a healthcare facility license in Syria?", {"session": "cat19"}),
    ("CAT 19 — Sector guides EN", "tourism_invest", "What licenses are needed for tourism investment?", {"session": "cat19"}),
    ("CAT 19 — Sector guides EN", "agriculture_export", "What are export rules for agricultural products?", {"session": "cat19"}),
    ("CAT 19 — Sector guides EN", "education_private", "Can foreigners establish private schools in Syria?", {"session": "cat19"}),
    # CAT 20 — Sector guides (Arabic)
    ("CAT 20 — Sector guides AR", "pharma_reg_ar", "كيف أحصل على ترخيص مصنع أدوية؟", {"session": "cat20"}),
    ("CAT 20 — Sector guides AR", "mining_license_ar", "ما شروط ترخيص الاستثمار التعديني؟", {"session": "cat20"}),
    ("CAT 20 — Sector guides AR", "insurance_sector_ar", "كيف يتم ترخيص شركة تأمين؟", {"session": "cat20"}),
    # CAT 21 — Compliance
    ("CAT 21 — Compliance", "aml_obligations", "What AML obligations apply to Syrian banks?", {"session": "cat21", "expect_intent": "compliance_check"}),
    ("CAT 21 — Compliance", "data_protection", "Is there a data protection law in Syria?", {"session": "cat21"}),
    ("CAT 21 — Compliance", "environment_permit", "What environmental permits are required for factories?", {"session": "cat21"}),
    # CAT 22 — Historical / status
    ("CAT 22 — Historical", "civil_code_1949_force", "Is the 1949 Syrian civil code still applicable?", {"session": "cat22"}),
    ("CAT 22 — Historical", "investment_law_10_1991", "What happened to Investment Law 10/1991?", {"session": "cat22"}),
    ("CAT 22 — Historical", "companies_decree_29", "What is Legislative Decree 29/2011 about?", {"session": "cat22"}),
    # CAT 23 — Mixed bilingual
    ("CAT 23 — Mixed", "tax_invest_mix", "قانون الاستثمار 18 — tax exemption duration?", {"session": "cat23"}),
    ("CAT 23 — Mixed", "labor_dismissal_mix", "Syrian labor law — إجراءات الفصل التعسفي", {"session": "cat23"}),
    ("CAT 23 — Mixed", "property_foreign_mix", "Law 11/2011 — هل يحق للأجنبي التملك؟", {"session": "cat23"}),
    # CAT 24 — Edge / refusal
    ("CAT 24 — Edge", "empty_context", "What is article 999 of nonexistent law 9999/2099?", {"session": "cat24"}),
    ("CAT 24 — Edge", "compare_uae", "How does UAE company law compare to Syria?", {"session": "cat24"}),
    ("CAT 24 — Edge", "single_word_tax", "ضريبة", {"session": "cat24"}),
    # CAT 25 — Retrieval ID anchors
    ("CAT 25 — Retrieval anchors", "foreign_ownership_law11", "What does Law 11/2011 say about foreign property ownership?", {"session": "cat25", "expect_retrieval_id": "SYR_LAW_11"}),
    ("CAT 25 — Retrieval anchors", "companies_29_2011", "What company types exist under Decree 29/2011?", {"session": "cat25", "expect_retrieval_id": "SYR_LAW_29"}),
    ("CAT 25 — Retrieval anchors", "arbitration_4_2008", "What are requirements for a valid arbitration agreement under Law 4/2008?", {"session": "cat25", "expect_retrieval_id": "SYR_LAW_4"}),
    ("CAT 25 — Retrieval anchors", "tax_evasion_25_2003_ar", "ما عقوبة التهرب الضريبي بموجب القانون 25؟", {"session": "cat25", "expect_intent": "tax_query", "expect_retrieval_id": "SYR_LAW_25"}),
    # CAT 26 — Persona variants
    ("CAT 26 — Personas", "lawyer_tax", "ما التزامات المكلف بضريبة الدخل؟", {"session": "cat26", "persona": "lawyer"}),
    ("CAT 26 — Personas", "investor_banking", "What legal risks exist for banking sector investors?", {"session": "cat26", "persona": "investor"}),
    ("CAT 26 — Personas", "sme_register", "كيف أسجل مؤسسة فردية صغيرة؟", {"session": "cat26", "persona": "sme_owner"}),
    ("CAT 26 — Personas", "ngo_compliance", "What compliance rules apply to NGOs operating in Syria?", {"session": "cat26", "persona": "ngo"}),
]


def expanded_case_tuples() -> list[tuple]:
    return list(_EXTRA)
