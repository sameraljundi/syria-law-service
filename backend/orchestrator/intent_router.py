import re
from orchestrator.schemas import Intent, OrchestratorRequest
from orchestrator import llm_client

# Arabic/English patterns — use (?:^|\s|$) instead of \b for Arabic Unicode
# Investment Law cited as the instrument (topic may include tax exemptions, etc.)
_INVESTMENT_LAW_RE = re.compile(r"investment\s+law|قانون\s+الاستثمار", re.IGNORECASE)

_PATTERNS: list[tuple[re.Pattern, Intent]] = [
    # Specific domains before generic law_lookup (queries often cite قانون + ضريبة)
    # Compliance — Arabic: امتثال  |  English: compliance, AML
    (re.compile(
        r"(?:^|\s)(compliance|conform|aml|anti[-\s]?money[-\s]?launder\w*|money[-\s]?launder\w*|امتثال)(?:\s|$|[؟?،,.])",
        re.IGNORECASE,
    ), Intent.COMPLIANCE_CHECK),
    # Tax
    (re.compile(r"(?:^|\s)(tax(?:es|ation)?|ضريب[ةي]|ضرائب)(?:\s|$|[؟?،,.])", re.IGNORECASE), Intent.TAX_QUERY),
    # Insurance
    (re.compile(r"(?:^|\s)(insurance|insure|تأمين)(?:\s|$|[؟?،,.])", re.IGNORECASE),     Intent.INSURANCE_QUERY),
    # Investment
    (re.compile(r"(?:^|\s)(invest(?:ment)?|opportunity|استثمار|فرصة)(?:\s|$|[؟?،,.])", re.IGNORECASE), Intent.INVESTMENT_QUERY),
    # Assessment / feasibility
    (re.compile(r"(?:^|\s)(assess(?:ment)?|feasib\w*|تقييم|جدوى)(?:\s|$|[؟?،,.])", re.IGNORECASE), Intent.OPPORTUNITY_ASSESSMENT),
    # Infrastructure
    (re.compile(r"(?:^|\s)(infrastructure|infra|بنية|ميناء|طريق)(?:\s|$|[؟?،,.])", re.IGNORECASE), Intent.INFRASTRUCTURE_PROJECT),
    # Analysis
    (re.compile(r"(?:^|\s)(analysis|analyse|analyze|تحليل|شرح)(?:\s|$|[؟?،,.])", re.IGNORECASE), Intent.LEGAL_ANALYSIS),
    # Law lookup — Arabic: قانون مرسوم مادة تشريع  |  English: law decree article
    (re.compile(r"(?:^|\s)(law|decree|article|قانون|مرسوم|مادة|تشريع)(?:\s|$|[؟?،,.])", re.IGNORECASE), Intent.LAW_LOOKUP),
]

# Also check for bare Arabic keywords anywhere in the string (no boundary needed)
_ARABIC_BARE: list[tuple[re.Pattern, Intent]] = [
    (re.compile(r"امتثال|متطلبات|غسل\s*الأموال|مكافحة\s*غسل"), Intent.COMPLIANCE_CHECK),
    (re.compile(r"ضريب[ةي]|ضرائب"),          Intent.TAX_QUERY),
    (re.compile(r"تأمين"),                    Intent.INSURANCE_QUERY),
    (re.compile(r"استثمار|فرصة"),             Intent.INVESTMENT_QUERY),
    (re.compile(r"تقييم|جدوى"),              Intent.OPPORTUNITY_ASSESSMENT),
    (re.compile(r"بنية.تحتية|ميناء"),         Intent.INFRASTRUCTURE_PROJECT),
    (re.compile(r"تحليل|شرح"),               Intent.LEGAL_ANALYSIS),
    (re.compile(r"قانون|مرسوم|مادة|تشريع"),  Intent.LAW_LOOKUP),
]

_SYS = ("Classify the query into one of: law_lookup, legal_analysis, compliance_check, "
        "investment_query, opportunity_assessment, tax_query, insurance_query, "
        "infrastructure_project, faq, system. Reply with ONLY the intent name.")


def route_intent(req: OrchestratorRequest) -> Intent:
    if req.intent_hint:
        return req.intent_hint

    q = req.query  # keep original case for Arabic
    ql = q.lower()

    # 1. Boundary-aware patterns (works well for English)
    for pattern, intent in _PATTERNS:
        if pattern.search(q):
            # "What does Investment Law 18 say about tax exemptions?" is law_lookup,
            # not a tax-domain query (tax is the topic of the cited investment law).
            if intent == Intent.TAX_QUERY and _INVESTMENT_LAW_RE.search(q):
                return Intent.LAW_LOOKUP
            return intent

    # 2. Bare Arabic keyword scan (Arabic doesn't use Latin word boundaries)
    for pattern, intent in _ARABIC_BARE:
        if pattern.search(q):
            return intent

    # 3. LLM fallback
    try:
        raw = llm_client.complete_text(
            f"Query: {req.query}", system=_SYS, temperature=0.0
        ).strip().lower()
        return Intent(raw)
    except Exception:
        return Intent.FAQ
