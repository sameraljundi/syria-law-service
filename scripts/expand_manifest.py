#!/usr/bin/env python3
"""Merge SYRIA.LAW descriptive + parliament.gov.sy metadata into the manifest."""
import json
import re
from pathlib import Path

MANIFEST = Path("data/ingestion_manifest.json")

DOMAIN_TO_SUBJECT = {
    "constitutional": ("01.01", "Constitutional law"),
    "administrative": ("01", "General provisions"),
    "civil": ("01.03", "Civil, commercial and family law"),
    "personal_status": ("01.03", "Civil, commercial and family law"),
    "commercial": ("01.03", "Civil, commercial and family law"),
    "financial": ("01.06", "Economic and social policy"),
    "tax": ("01.06", "Economic and social policy"),
    "investment": ("01.06", "Economic and social policy"),
    "criminal": ("01.04", "Criminal and penal law"),
    "labor": ("01.02", "Labour codes, general labour and employment acts"),
    "infrastructure": ("01.06", "Economic and social policy"),
    "intellectual_property": ("01.03", "Civil, commercial and family law"),
}

# parliament.gov.sy dropdown codes — English labels only in manifest
DOMAIN_TO_CATEGORY = {
    "constitutional": ("16", "Constitution and Basic Laws"),
    "administrative": ("75", "Executive Branch Laws"),
    "civil": ("95", "Civil Laws"),
    "personal_status": ("48", "Muslim Personal Status"),
    "criminal": ("151", "General Penal Laws"),
    "labor": ("89", "Labour Laws"),
    "commercial": ("95", "Civil Laws"),
    "financial": ("95", "Civil Laws"),
    "tax": ("95", "Civil Laws"),
    "investment": ("95", "Civil Laws"),
    "infrastructure": ("95", "Civil Laws"),
    "intellectual_property": ("95", "Civil Laws"),
}

INSTRUMENT_TYPES = {
    "1": "Law",
    "2": "Decree",
    "3": "Legislative Decree",
    "4": "Republican Decision",
    "5": "Decision",
    "6": "Parliamentary Decree",
    "7": "Law by Decree",
}

ISSUING_AUTHORITIES = {
    "10": "Presidency of the Republic",
    "18": "Head of State",
    "9": "Presidency of the Council of Ministers",
    "16": "Speaker of the People's Assembly",
    "11": "High Commissioner",
    "12": "Martial Law Governor",
    "15": "President of the National Revolutionary Command Council",
    "13": "Regional Command",
    "14": "French High Commissioner",
}

LEGISLATIVE_TERMS = [
    ("27", "Third Legislative Term 2020-2024", 2020, 2024),
    ("26", "Second Legislative Term 2016-2020", 2016, 2020),
    ("1", "First Legislative Term 2012-2016", 2012, 2016),
    ("25", "Ninth Legislative Term 2007-2011", 2007, 2011),
    ("24", "Eighth Legislative Term 2003-2007", 2003, 2007),
    ("23", "Seventh Legislative Term 1998-2002", 1998, 2002),
    ("22", "Sixth Legislative Term 1994-1998", 1994, 1998),
    ("21", "Fifth Legislative Term 1990-1994", 1990, 1994),
    ("20", "Fourth Legislative Term 1986-1990", 1986, 1990),
    ("19", "Third Legislative Term 1981-1985", 1981, 1985),
    ("18", "Second Legislative Term 1977-1981", 1977, 1981),
    ("17", "First Legislative Term 1973-1977", 1973, 1977),
    ("16", "Appointment Council 1971-1973", 1971, 1973),
    ("14", "National Revolutionary Council 1965-1966", 1965, 1966),
    ("13", "Constituent Assembly 1961-1963", 1961, 1963),
    ("12", "United Arab Republic Assembly 1958-1961", 1958, 1961),
    ("10", "Sixth Parliamentary Term 1954-1958", 1954, 1958),
    ("9", "Fifth Parliamentary Term 1950-1953", 1950, 1953),
    ("8", "Fourth Parliamentary Term 1947-1949", 1947, 1949),
    ("7", "Third Parliamentary Term 1943-1947", 1943, 1947),
    ("6", "Second Parliamentary Term 1936-1939", 1936, 1939),
    ("5", "First Parliamentary Term 1932-1933", 1932, 1933),
]

VALIDITY_BY_STATUS = {
    "in_force": "Law Effective",
    "amended": "Law Modified",
    "repealed": "Law Unenforced",
    "draft": "Warning",
}

DEPRECATED_REGISTER_FIELDS = ("validity_code", "title_official_ar")

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _parse_promulgation_date(text: str | None) -> str | None:
    if not text:
        return None
    iso = re.search(r"\b(20\d{2}|19\d{2})-(\d{2})-(\d{2})\b", text)
    if iso:
        return iso.group(0)
    m = re.search(
        r"\b(?:on\s+)?(\w+)\s+(\d{1,2}),?\s+(19\d{2}|20\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if m:
        month = _MONTHS.get(m.group(1).lower())
        if month:
            return f"{m.group(3)}-{month:02d}-{int(m.group(2)):02d}"
    return None


def _infer_instrument(reference: str | None, canonical_id: str) -> tuple[str | None, str | None]:
    ref = (reference or "").lower()
    cid = canonical_id.upper()
    if "constitution" in ref or "CONSTITUTION" in cid:
        return "1", INSTRUMENT_TYPES["1"]
    if "legislative decree" in ref or cid.startswith("SYR_DECREE_"):
        return "3", INSTRUMENT_TYPES["3"]
    if re.search(r"\blaw\b", ref) or cid.startswith("SYR_LAW_"):
        return "1", INSTRUMENT_TYPES["1"]
    if "decree" in ref:
        return "2", INSTRUMENT_TYPES["2"]
    return None, None


def _infer_issuing_authority(promulgation: str | None, year: int | None) -> tuple[str | None, str | None]:
    text = (promulgation or "").lower()
    if "people's assembly" in text or "people’s assembly" in text or "approved by" in text:
        return "16", ISSUING_AUTHORITIES["16"]
    if "president" in text or "promulgated" in text:
        if year and year < 1963:
            return "18", ISSUING_AUTHORITIES["18"]
        return "10", ISSUING_AUTHORITIES["10"]
    if year and year < 1946:
        return "14", ISSUING_AUTHORITIES["14"]
    return None, None


def _infer_legislative_term(year: int | None) -> tuple[str, str]:
    if year is None:
        return "0", "Unspecified"
    for code, label, start, end in LEGISLATIVE_TERMS:
        if start <= year <= end:
            return code, label
    return "0", "Unspecified"


def _infer_validity(status: str | None) -> str:
    return VALIDITY_BY_STATUS.get(status or "in_force", "Law Effective")


def _infer_category(domain: str | None) -> tuple[str | None, str | None]:
    return DOMAIN_TO_CATEGORY.get(domain or "", (None, None))


def _build_official_title_en(doc: dict) -> str | None:
    title_en = doc.get("title_en")
    reference = doc.get("reference")
    if reference and title_en:
        return f"{reference} — {title_en}"
    return title_en or reference


PARLIAMENT_FIELDS = (
    "instrument_type_code",
    "instrument_type",
    "issuing_authority_code",
    "issuing_authority",
    "legislative_term_id",
    "legislative_term",
    "validity",
    "category_code",
    "category",
    "promulgation_date",
    "title_official_en",
)

CLASSIFICATION_FIELDS = (
    "scope",
    "type_of_text",
    "subject_classification",
    "subject_classification_code",
    "adopted_date",
    "entry_into_force_date",
    "end_of_application_date",
    "application_note",
    "repealed_text_reference",
)

METADATA_FIELDS = PARLIAMENT_FIELDS + CLASSIFICATION_FIELDS


def _infer_type_of_text(doc: dict, register: dict) -> str:
    cid = doc.get("canonical_id", "").upper()
    if "CONSTITUTION" in cid:
        return "Constitution"
    instrument = register.get("instrument_type")
    if instrument == "Law":
        return "Law"
    if instrument in INSTRUMENT_TYPES.values() and instrument != "Law":
        return "Regulation, Decree, Ordinance"
    return "Law"


def _build_repealed_text_reference(doc: dict, by_id: dict[str, dict]) -> str | None:
    if doc.get("repealed_text_reference"):
        return doc["repealed_text_reference"]
    supersedes = doc.get("supersedes")
    if not supersedes:
        return None
    old = by_id.get(supersedes)
    if not old:
        return supersedes
    date = old.get("adopted_date") or old.get("promulgation_date") or str(old.get("year", ""))
    title = old.get("title_en") or supersedes
    return f"{date} ({supersedes}) {title}."


def infer_classification(doc: dict, register: dict, by_id: dict[str, dict]) -> dict:
    """NATLEX-style classification metadata (English)."""
    domain = doc.get("domain")
    code, label = DOMAIN_TO_SUBJECT.get(domain or "", (None, None))
    fields = {
        "scope": "National",
        "type_of_text": _infer_type_of_text(doc, register),
        "subject_classification": label,
        "subject_classification_code": code,
        "adopted_date": register.get("promulgation_date"),
        "entry_into_force_date": doc.get("effective_date"),
        "end_of_application_date": doc.get("end_of_application_date"),
        "application_note": doc.get("application_note"),
        "repealed_text_reference": _build_repealed_text_reference(doc, by_id),
    }
    return {k: v for k, v in fields.items() if v is not None}


def infer_parliament(doc: dict) -> dict:
    """Build flat register metadata (English labels) from document fields."""
    status = doc.get("status", "in_force")
    year = doc.get("year")
    reference = doc.get("reference")
    promulgation = doc.get("date_of_promulgation")

    mode_code, instrument = _infer_instrument(reference, doc.get("canonical_id", ""))
    dep_code, issuing = _infer_issuing_authority(promulgation, year)
    rid_code, term = _infer_legislative_term(year)
    validity = _infer_validity(status)
    cat_code, category = _infer_category(doc.get("domain"))
    prom_date = doc.get("promulgation_date") or _parse_promulgation_date(promulgation)

    fields = {
        "instrument_type_code": mode_code,
        "instrument_type": instrument,
        "issuing_authority_code": dep_code,
        "issuing_authority": issuing,
        "legislative_term_id": rid_code,
        "legislative_term": term,
        "validity": validity,
        "category_code": cat_code,
        "category": category,
        "promulgation_date": prom_date,
        "title_official_en": _build_official_title_en(doc),
    }
    return {k: v for k, v in fields.items() if v is not None}


def merge_doc(base: dict, patch: dict) -> dict:
    """Merge patch into document. Legacy nested 'parliament' keys are lifted flat."""
    out = dict(base)
    parliament_patch = patch.pop("parliament", None)
    out.update(patch)
    if parliament_patch:
        out.update(parliament_patch)
    return out


def enrich_metadata(doc: dict, by_id: dict[str, dict]) -> dict:
    """Refresh flat register + classification fields (English labels)."""
    doc.pop("parliament", None)
    for key in DEPRECATED_REGISTER_FIELDS:
        doc.pop(key, None)
    register = infer_parliament(doc)
    classification = infer_classification(doc, register, by_id)
    combined = {**register, **classification}
    for key in METADATA_FIELDS:
        if doc.get(key) is not None:
            continue
        if key in combined:
            doc[key] = combined[key]
        else:
            doc.pop(key, None)
    return doc


def apply_metadata_patch(doc: dict, patch: dict) -> dict:
    """Apply explicit metadata-field overrides from a patch."""
    metadata = {k: v for k, v in patch.items() if k in METADATA_FIELDS}
    if metadata:
        doc.update(metadata)
    return doc


enrich_parliament = enrich_metadata
apply_register_patch = apply_metadata_patch

# Descriptive patches keyed by canonical_id
PATCHES = {
    "SYR_CONSTITUTION_2012": {
        "reference": "Constitution of the Syrian Arab Republic 2012",
        "date_of_promulgation": "Adopted February 26, 2012",
        "relevant_provisions": "Fundamental rights, state structure, separation of powers, and constitutional amendment procedures.",
        "historical_context": "Adopted during the Syrian conflict; replaced the 1973 constitution.",
        "status": "repealed",
        "superseded_by": "SYR_CONSTITUTION_2025",
        "type_of_text": "Constitution",
        "subject_classification": "Constitutional law",
        "subject_classification_code": "01.01",
        "scope": "National",
        "adopted_date": "2012-02-26",
        "entry_into_force_date": "2012-02-27",
        "validity": "Law Unenforced",
    },
    "SYR_LAW_84_1949_CIVIL": {
        "reference": "Legislative Decree 84/1949",
        "date_of_promulgation": "Promulgated by President Husni Zaim on May 18, 1949",
        "relevant_provisions": "1,130 provisions covering contracts, torts, sale of goods, securities, insolvency, assignment, property, lease agreements, obligations of contractors and architects, employment, commercial agency, inheritance, etc.",
        "related_legislation": "Various areas legislated separately: Commercial Code (Law 33/2007), Companies Law (Decree 29/2011), Employment Law (17/2010), Landlord and Tenant Law (6/2001).",
        "historical_context": "Produced during President Husni Zaim's 138-day rule; remains foundational Syrian private law.",
        "instrument_type_code": "3",
        "instrument_type": "Legislative Decree",
        "issuing_authority_code": "18",
        "issuing_authority": "Head of State",
        "legislative_term_id": "8",
        "legislative_term": "Fourth Parliamentary Term 1947-1949",
        "promulgation_date": "1949-05-18",
        "category_code": "95",
        "category": "Civil Laws",
    },
    "SYR_LAW_33_2007_COMMERCIAL": {
        "reference": "Law 33/2007",
        "date_of_promulgation": "Approved by the People's Assembly on November 27, 2007; promulgated by President Bashar Al-Assad on December 9, 2007",
        "relevant_provisions": "Four books: (1) General Principles of Commerce, Merchants and Commercial Establishments; (2) Commercial Contracts (mortgages, agencies, brokerages, banking); (3) Negotiable Instruments (bills of exchange, promissory notes, cheques, bonds); (4) Insolvency (voluntary arrangements and bankruptcy).",
        "related_legislation": "Replaces the old Commercial Code in Legislative Decree 149/1949.",
        "historical_context": "Adopted as Syria shifted toward a social market economy to promote the Syrian market for local and foreign investors.",
        "files": {"ar": "data/raw/commercial_33_2007_ar", "en": "data/raw/commercial-law_en"},
    },
    "SYR_LAW_18_2021": {
        "reference": "Law 18/2021",
        "date_of_promulgation": "Approved by the People's Assembly on April 19, 2021; promulgated by President Bashar Al-Assad on May 19, 2021",
        "effective_date": "2021-05-19",
        "supersedes": "SYR_DECREE_8_2007_INVESTMENT",
        "relevant_provisions": "Simplifies SIA licensing; tax/customs exemptions for projects of national interest; special economic zones; licensed investment terms cannot be surprise-amended; tax exemptions up to complete exemption; profit repatriation; dedicated arbitration center at Federation of Syrian Chambers of Commerce.",
        "related_legislation": "Repeals and replaces Legislative Decree 8/2007.",
        "historical_context": "Issued during a severe economic crisis in Syria.",
        "files": {"ar": "data/raw/The_Syrian Investment_Law_No_18_ar", "en": "data/raw/The_Syrian Investment_Law_No_18_en"},
        "issuing_authority_code": "16",
        "issuing_authority": "Speaker of the People's Assembly",
        "legislative_term_id": "26",
        "legislative_term": "Second Legislative Term 2016-2020",
        "promulgation_date": "2021-05-19",
    },
    "SYR_LAW_59_1953_PERSONAL_STATUS": {
        "reference": "Legislative Decree 59/1953",
        "date_of_promulgation": "Promulgated by President Adib Shishakli on September 17, 1953",
        "relevant_provisions": "Six books: Marriage; Dissolution of Marriage; Childbirth and Consequences; Guardianship; Wills; Inheritance.",
        "related_legislation": "Repeals the Ottoman Law of Family Rights. Amended by Law 34/1975 and Decree 76/2010 (inheritance). Complemented by Civil Code and Civil Procedure Code.",
        "historical_context": "Promulgated shortly after Shishakli assumed the presidency, months before his government collapsed.",
    },
    "SYR_LAW_148_1949_PENAL": {
        "reference": "Legislative Decree 148/1949",
        "date_of_promulgation": "Promulgated by President Husni Zaim on June 22, 1949",
        "relevant_provisions": "756 provisions addressing crimes against persons, property, the state, commerce and finance, intellectual property infringements, corruption in public bodies, etc.",
        "related_legislation": "",
        "historical_context": "Produced during Zaim's brief rule; remains in force.",
        "files": {"ar": "data/raw/penal_148_1949_ar", "en": "data/raw/criminal-law_en"},
    },
    "SYR_LAW_17_2010_LABOR": {
        "reference": "Law 17/2010",
        "date_of_promulgation": "Approved by the People's Assembly on March 29, 2010; promulgated by President Bashar Al-Assad on April 12, 2010",
        "relevant_provisions": "Employment contracts (fixed-term, work-specific, indefinite-term); collective labour agreements; termination rules (easier than prior law); working hours and leave; excludes agricultural sector (Law 56/2004) and public sector (Law 50/2004).",
        "related_legislation": "Repeals Law 91/1959.",
        "historical_context": "Part of the social market economy shift to promote investment.",
        "issuing_authority_code": "16",
        "issuing_authority": "Speaker of the People's Assembly",
        "promulgation_date": "2010-04-12",
        "category_code": "89",
        "category": "Labour Laws",
    },
    "SYR_LAW_29_2011_COMPANIES": {
        "reference": "Legislative Decree 29/2011",
        "date_of_promulgation": "Promulgated by President Bashar Al-Assad on February 14, 2011",
        "relevant_provisions": "Permits Public JSC, Private JSC, LLC, General Partnership, Limited Partnership. No general foreign ownership restrictions. Public JSCs must offer minimum 25% to public subscribers.",
        "related_legislation": "Originally part of Commercial Code 149/1949; enacted separately as Law 3/2008, then Decree 29/2011 repeals Law 3/2008 and reintroduces Private JSCs.",
        "historical_context": "Builds on liberalized company incorporation under the social market economy.",
        "files": {"ar": "data/raw/companies_29_2011_ar", "en": "data/raw/company-law_en"},
    },
    "SYR_LAW_276_1969_NATIONALITY": {
        "reference": "Legislative Decree 276/1969",
        "date_of_promulgation": "Promulgated by President Nour Al-Din Atassi on November 24, 1969",
        "relevant_provisions": "Adopts jus sanguinis (father's nationality determines citizenship). Minister of Interior regulates naturalization with expedited process for Arabs.",
        "related_legislation": "Repeals Legislative Decree 67/1961.",
        "historical_context": "Reflects the pan-Arab approach of the Baath Party at enactment.",
        "files": {"ar": "data/raw/nationality_276_1969_ar", "en": "data/raw/nationality-law_en"},
    },
    "SYR_LAW_43_2005_INSURANCE": {
        "reference": "Legislative Decree 43/2005",
        "date_of_promulgation": "Promulgated by President Bashar Al-Assad on May 6, 2005",
        "relevant_provisions": "Private insurance and reinsurance as joint stock companies; foreign participation uncapped; minimum capital SYP 700M–1.2B; Prime Minister approves applications.",
        "related_legislation": "Repeals Law 195/1959. Sector supervised by Syrian Insurance Supervisory Commission (Decree 68/2004).",
        "historical_context": "Reverses Nasser-era nationalization; enacted during economic liberalization.",
        "files": {"ar": "data/raw/insurance_43_2005_ar", "en": "data/raw/insurance-law_en"},
    },
    "SYR_LAW_24_2003_INCOME_TAX": {
        "reference": "Law 24/2003",
        "date_of_promulgation": "Approved by the People's Assembly on October 28, 2003; promulgated by President Bashar Al-Assad on November 13, 2003",
        "relevant_provisions": "Significantly lowered rates vs prior legislation. Commercial establishments 10–28%; corporate tax usually 22%; payroll tax 5–22%.",
        "related_legislation": "Replaced Legislative Decree 85/1949. Amended by Laws 60/2004, 41/2005; Decrees 51/2006, 10/2015, 42/2011.",
        "historical_context": "Part of 2003 taxation reform package during economic liberalization.",
        "files": {"ar": "data/raw/income_tax_24_2003_ar", "en": "data/raw/taxation-law_en"},
    },
    "SYR_LAW_38_2006_CUSTOMS": {
        "reference": "Law 38/2006",
        "date_of_promulgation": "Approved by the People's Assembly on June 27, 2006; promulgated by President Bashar Al-Assad on July 6, 2006",
        "relevant_provisions": "Reforms customs administration. Duties on imported goods generally 1–30%.",
        "related_legislation": "Part of 2003 taxation reforms.",
        "historical_context": "Passed as part of taxation reforms initiated in 2003.",
    },
    "SYR_DECREE_5_2016_PPP": {
        "title_en": "Public-Private Partnership Law",
        "law_number": "5",
        "reference": "Law 5/2016",
        "date_of_promulgation": "Approved by the People's Assembly on December 29, 2015; promulgated by President Bashar Al-Assad on January 10, 2016",
        "relevant_provisions": "PPP Council (chaired by PM), PPP Bureau, Tender Evaluation Committee. Investment incentives including financial repatriation. Long-term contractual arrangements for public services.",
        "related_legislation": "Necessary because Public Procurement Law 51/2004 lacks PPP mechanisms. Related to Electricity Law 32/2010.",
        "historical_context": "Enacted during internal conflict to facilitate infrastructure rehabilitation through private investment.",
        "files": {"ar": "data/raw/ppp_law_arabic", "en": "data/raw/public-procurement-law_en"},
    },
    "SYR_LAW_4_2008_ARBITRATION": {
        "reference": "Law 4/2008",
        "date_of_promulgation": "Approved by the People's Assembly on March 17, 2008; promulgated by President Bashar Al-Assad on March 25, 2008",
        "relevant_provisions": "Based on UNCITRAL Model Law. Governs domestic and international commercial arbitration. Awards final; nullity only for procedural irregularities or public order violations. Syria ratified New York Convention 1958.",
        "related_legislation": "Replaces arbitration provisions in Articles 506–534 of the former Civil Procedure Code.",
        "historical_context": "Intended to reassure investors during shift to social market economy (declared 2005).",
        "files": {"ar": "data/raw/arbitration_4_2008_ar", "en": "data/raw/court-system_en"},
    },
    "SYR_LAW_33_2018_REAL_ESTATE_REGISTRY": {
        "reference": "Law 33/2018",
        "relevant_provisions": "Governs real estate registration and property ownership records.",
        "related_legislation": "Complements Civil Code property provisions and Foreign Ownership Law 11/2011.",
    },
    "SYR_LAW_112_1950_CRIMINAL_PROCEDURE": {
        "reference": "Legislative Decree 112/1950",
        "date_of_promulgation": "Promulgated by President Hashim Atassi on March 13, 1950",
        "relevant_provisions": "Governs criminal courts (Magistrates, First Instance, Appeal, Cassation). Public Prosecutor prosecutes on behalf of the state.",
        "historical_context": "Enacted during brief civilian rule between Zaim's collapse and Shishakli's rise.",
    },
}

# Replace / fix entries
FIXES = {
    "SYR_LAW_6_2001_LANDLORD_TENANT": {
        "domain": "civil",
    },
    "SYR_LAW_7_2014_COMPETITION": {
        "canonical_id": "SYR_LAW_7_2008_COMPETITION",
        "year": 2008,
        "reference": "Law 7/2008",
        "date_of_promulgation": "Approved by the People's Assembly on March 31, 2008; promulgated by President Bashar Al-Assad on April 3, 2008",
        "relevant_provisions": "Establishes Competition Protection and Anti-Monopoly Commission. Pricing by supply/demand. Anti-competitive agreements prohibited. Market share >30% must be notified.",
        "historical_context": "Part of social market economy shift.",
        "files": {"ar": "data/raw/competition_7_2008_ar", "en": "data/raw/commercial-law_en"},
    },
    "SYR_LAW_14_2015_CONSUMER_PROTECTION": {
        "status": "repealed",
        "superseded_by": "SYR_DECREE_8_2021_CONSUMER_PROTECTION",
        "related_legislation": "Repealed and replaced by Legislative Decree 8/2021.",
    },
    "SYR_LAW_55_2004_STATE_COUNCIL": {
        "canonical_id": "SYR_DECREE_55_1959_STATE_COUNCIL",
        "status": "repealed",
        "superseded_by": "SYR_LAW_32_2019_COUNCIL_STATE",
        "related_legislation": "Replaced by Council of State Administrative Law 32/2019.",
    },
    "SYR_LAW_24_2019_SOCIAL_SECURITY": {
        "canonical_id": "SYR_DECREE_92_1959_SOCIAL_SECURITY",
        "law_number": "92",
        "year": 1959,
        "reference": "Legislative Decree 92/1959",
        "date_of_promulgation": "Promulgated by President Gamal Abdel-Nasser on December 5, 1959",
        "relevant_provisions": "GESS handles pensions and workplace accident insurance. Employer contributes 17% + 7% of salary.",
        "related_legislation": "Amended by Law 78/2001.",
        "historical_context": "Part of Nasser-era socialist reforms.",
        "files": {"ar": "data/raw/social_security_92_1959_ar", "en": "data/raw/employment-law_en"},
    },
    "SYR_LAW_8_2021_IP": {
        "canonical_id": "SYR_LAW_18_2012_PATENT",
        "title_en": "Patent Law",
        "title_ar": "قانون براءات الاختراع",
        "law_number": "18",
        "year": 2012,
        "reference": "Law 18/2012",
        "date_of_promulgation": "Approved March 29, 2012; promulgated March 30, 2012",
        "relevant_provisions": "Patent valid 20 years non-renewable. Applications to Patent Office.",
        "related_legislation": "Repeals Legislative Decree 47/1946.",
        "files": {"ar": "data/raw/patent_18_2012_ar", "en": "data/raw/intellectual-property-law_en"},
    },
}

NEW_DOCS = [
    {
        "canonical_id": "SYR_CONSTITUTION_2025",
        "title_en": "Constitutional Declaration of the Syrian Arab Republic",
        "title_ar": "الإعلان الدستوري للجمهورية العربية السورية",
        "law_number": "—",
        "year": 2025,
        "domain": "constitutional",
        "status": "in_force",
        "supersedes": "SYR_CONSTITUTION_2012",
        "reference": "Constitutional Declaration of the Syrian Arab Republic 2025",
        "date_of_promulgation": "Adopted March 13, 2025",
        "relevant_provisions": "Transitional constitutional framework governing the Syrian Arab Republic during a five-year transition period.",
        "historical_context": "Adopted following the 2024–2025 political transition; replaces the 2012 constitution during the transition period ending 2030.",
        "keywords": ["constitution", "constitutional declaration", "transition"],
        "files": {"ar": None, "en": None},
        "type_of_text": "Constitution",
        "subject_classification": "Constitutional law",
        "subject_classification_code": "01.01",
        "scope": "National",
        "adopted_date": "2025-03-13",
        "entry_into_force_date": "2025-07",
        "end_of_application_date": "2030",
        "application_note": "Five year transition period.",
        "repealed_text_reference": "2012-02-26 (SYR_CONSTITUTION_2012) The Syrian Arab Republic Constitution of 2012.",
        "validity": "Law Effective",
        "promulgation_date": "2025-03-13",
    },
    {
        "canonical_id": "SYR_DECREE_149_1949_COMMERCIAL",
        "title_en": "Commercial Code (former, Legislative Decree 149/1949)",
        "title_ar": "قانون التجارة (المرسوم 149/1949 - ملغى)",
        "law_number": "149", "year": 1949, "domain": "commercial", "status": "repealed",
        "superseded_by": "SYR_LAW_33_2007_COMMERCIAL",
        "related_legislation": "Replaced by Commercial Code Law 33/2007.",
        "keywords": ["commerce", "historical"],
        "files": {"ar": None, "en": None},
    },
    {
        "canonical_id": "SYR_DECREE_8_2007_INVESTMENT",
        "title_en": "Investment Law (former, Legislative Decree 8/2007)",
        "title_ar": "قانون الاستثمار (المرسوم 8/2007 - ملغى)",
        "law_number": "8", "year": 2007, "domain": "investment", "status": "repealed",
        "superseded_by": "SYR_LAW_18_2021",
        "keywords": ["investment", "historical"],
        "files": {"ar": None, "en": "data/raw/investment-laws_en"},
    },
    {
        "canonical_id": "SYR_DECREE_8_2021_CONSUMER_PROTECTION",
        "title_en": "Consumer Protection Law",
        "title_ar": "قانون حماية المستهلك",
        "law_number": "8", "year": 2021, "domain": "commercial", "status": "in_force",
        "reference": "Legislative Decree 8/2021",
        "date_of_promulgation": "Promulgated by President Bashar Al-Assad on April 12, 2021",
        "supersedes": "SYR_LAW_14_2015_CONSUMER_PROTECTION",
        "relevant_provisions": "Harsher penalties for market manipulators; mandatory consumer guarantees; administrative pricing on essential goods; prison 2/5/7 years for price manipulation and fraudulent trading in subsidized goods.",
        "related_legislation": "Repeals and replaces Law 14/2015.",
        "historical_context": "Issued during severe economic crisis, hyperinflation and market abuses.",
        "keywords": ["consumer protection", "pricing", "penalties"],
        "files": {"ar": "data/raw/consumer_protection_8_2021_ar", "en": "data/raw/commercial-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_7_2008_COMPETITION",
        "title_en": "Competition and Anti-Monopoly Law",
        "title_ar": "قانون المنافسة ومنع الاحتكار",
        "law_number": "7", "year": 2008, "domain": "commercial", "status": "in_force",
        "reference": "Law 7/2008",
        "date_of_promulgation": "Approved March 31, 2008; promulgated April 3, 2008",
        "relevant_provisions": "Competition Protection and Anti-Monopoly Commission; pricing by supply/demand; concentrations >30% market share must be notified.",
        "historical_context": "Social market economy shift.",
        "keywords": ["competition", "monopoly", "antitrust"],
        "files": {"ar": "data/raw/competition_7_2008_ar", "en": "data/raw/commercial-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_32_2019_COUNCIL_STATE",
        "title_en": "Council of State Administrative Law",
        "title_ar": "قانون مجلس الدولة",
        "law_number": "32", "year": 2019, "domain": "administrative", "status": "in_force",
        "reference": "Law 32/2019",
        "date_of_promulgation": "Approved November 14, 2019; promulgated December 16, 2019",
        "supersedes": "SYR_DECREE_55_1959_STATE_COUNCIL",
        "relevant_provisions": "Independent judicial body for administrative disputes involving government/public sector; advisory opinions to ministries; arbitration award enforcement for public sector.",
        "related_legislation": "Replaces Legislative Decree 55/1959. Refers to Civil Procedure Code and Arbitration Law 4/2008 where applicable.",
        "historical_context": "Replaced 60-year-old law during drawdown of conflict.",
        "keywords": ["state council", "administrative courts", "arbitration"],
        "files": {"ar": "data/raw/council_state_32_2019_ar", "en": "data/raw/court-system_en"},
    },
    {
        "canonical_id": "SYR_DECREE_55_1959_STATE_COUNCIL",
        "title_en": "State Council Law (former, Legislative Decree 55/1959)",
        "title_ar": "قانون مجلس الدولة (1959 - ملغى)",
        "law_number": "55", "year": 1959, "domain": "administrative", "status": "repealed",
        "superseded_by": "SYR_LAW_32_2019_COUNCIL_STATE",
        "keywords": ["state council", "historical"],
        "files": {"ar": None, "en": None},
    },
    {
        "canonical_id": "SYR_LAW_98_1961_JUDICIAL_AUTHORITY",
        "title_en": "Judicial Authority Law",
        "title_ar": "قانون السلطة القضائية",
        "law_number": "98", "year": 1961, "domain": "administrative", "status": "in_force",
        "reference": "Law 98/1961",
        "date_of_promulgation": "Promulgated by President Maamoun Kuzbari on November 15, 1961",
        "relevant_provisions": "Establishes Supreme Judicial Council headed by President and Minister of Justice; appoints, dismisses and transfers judges.",
        "historical_context": "Established less than two months after dissolution of the United Arab Republic.",
        "keywords": ["judiciary", "supreme judicial council"],
        "files": {"ar": None, "en": "data/raw/court-system_en"},
    },
    {
        "canonical_id": "SYR_LAW_51_2004_PUBLIC_PROCUREMENT",
        "title_en": "Public Procurement Law",
        "title_ar": "قانون الصفقات العامة",
        "law_number": "51", "year": 2004, "domain": "administrative", "status": "in_force",
        "reference": "Law 51/2004",
        "date_of_promulgation": "Approved November 24, 2004; promulgated December 9, 2004",
        "relevant_provisions": "Six procedures: Direct Purchase, Public Tenders, Invitations for Quotations, Competitions, Direct Contracts, Subcontractor Agreements. Bid and performance bonds.",
        "related_legislation": "PPP Law 5/2016 supplements for major partnership projects.",
        "historical_context": "Updated procurement during economic liberalization.",
        "keywords": ["procurement", "tenders", "public contracts"],
        "files": {"ar": None, "en": "data/raw/public-procurement-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_32_2010_ELECTRICITY",
        "title_en": "Electricity Law",
        "title_ar": "قانون الكهرباء",
        "law_number": "32", "year": 2010, "domain": "infrastructure", "status": "in_force",
        "reference": "Law 32/2010",
        "date_of_promulgation": "Approved November 2, 2010; promulgated November 14, 2010",
        "relevant_provisions": "Invites local and foreign investors to generate and distribute electricity; promotes renewable resources.",
        "historical_context": "Adopted after government formally embraced PPP for major infrastructure.",
        "keywords": ["electricity", "energy", "renewable", "PPP"],
        "files": {"ar": None, "en": "data/raw/electricity-sector_en"},
    },
    {
        "canonical_id": "SYR_LAW_28_2001_BANKING",
        "title_en": "Banking Law",
        "title_ar": "قانون المصارف",
        "law_number": "28", "year": 2001, "domain": "financial", "status": "in_force",
        "reference": "Law 28/2001",
        "date_of_promulgation": "Approved March 29, 2001; promulgated April 16, 2001",
        "relevant_provisions": "Private banks as JSCs; foreign participation up to 60%; minimum capital SYP 10 billion; financial repatriation permitted.",
        "related_legislation": "Amended by Law 3/2010. Supervised by Monetary and Credit Council (Law 23/2002).",
        "historical_context": "Reverses Nasser/Baath nationalization; first step in banking liberalization.",
        "keywords": ["banking", "finance", "foreign ownership"],
        "files": {"ar": None, "en": "data/raw/banking-sector_en"},
    },
    {
        "canonical_id": "SYR_LAW_11_2011_FOREIGN_OWNERSHIP",
        "title_en": "Foreign Ownership of Real Estate Law",
        "title_ar": "قانون تملك غير السوريين للعقارات",
        "law_number": "11", "year": 2011, "domain": "civil", "status": "in_force",
        "reference": "Law 11/2011",
        "date_of_promulgation": "Approved March 31, 2011; promulgated April 10, 2011",
        "relevant_provisions": "Foreign families may purchase residence min 140 sqm; two-year waiting period before resale; eased inheritance restrictions.",
        "related_legislation": "Reduced restrictions in Law 11/2008, which overturned Decree 189/1952.",
        "historical_context": "Social market economy shift to attract foreign investors.",
        "keywords": ["foreign ownership", "real estate", "property"],
        "files": {"ar": None, "en": "data/raw/property-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_20_2015_LANDLORD_TENANT",
        "title_en": "Landlord and Tenant Law",
        "title_ar": "قانون الإيجار",
        "law_number": "20", "year": 2015, "domain": "civil", "status": "in_force",
        "reference": "Law 20/2015",
        "date_of_promulgation": "Approved November 4, 2015; promulgated November 11, 2015",
        "supersedes": "SYR_LAW_6_2001_LANDLORD_TENANT",
        "relevant_provisions": "Parties set rental prices freely; fixed-term leases permitted; commercial lease assignment requires 10% of property value payment to landlord.",
        "related_legislation": "Replaces Law 6/2001. Prior leases under Decree 111/1952 and Law 6/2001 remain governed by them.",
        "historical_context": "Enacted during internal conflict affecting property leasing sector.",
        "keywords": ["lease", "rent", "landlord", "tenant"],
        "files": {"ar": None, "en": "data/raw/property-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_15_2021_REAL_ESTATE_SALES_TAX",
        "title_en": "Real Estate Sales Tax Law",
        "title_ar": "قانون ضريبة المبيعات العقارية",
        "law_number": "15", "year": 2021, "domain": "tax", "status": "in_force",
        "reference": "Law 15/2021",
        "date_of_promulgation": "Approved March 25, 2021; promulgated March 29, 2021; effective May 3, 2021",
        "effective_date": "2021-05-03",
        "relevant_provisions": "Sales tax on actual market value: 1% residential, 2% zoned land, 1% unzoned land, 3% non-residential. Rental income tax 5% residential / 10% non-residential.",
        "related_legislation": "Repeals Law 41/2005 and Decree 52/2006.",
        "historical_context": "Issued during severe economic crisis.",
        "keywords": ["real estate tax", "property sales", "transfer tax"],
        "files": {"ar": "data/raw/Tax_Law_for_Property_Sales_2021_ar", "en": "data/raw/taxation-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_3_2013_ECONOMIC_CRIMINAL",
        "title_en": "Economic Criminal Code",
        "title_ar": "قانون العقوبات الاقتصادية",
        "law_number": "3", "year": 2013, "domain": "criminal", "status": "in_force",
        "reference": "Law 3/2013",
        "date_of_promulgation": "Approved March 17, 2013; promulgated March 20, 2013",
        "relevant_provisions": "Economic crimes: harming public property, wasting public funds, bribery, smuggling.",
        "related_legislation": "Repeals Legislative Decree 37/1966.",
        "historical_context": "Enacted during internal conflict in response to unrest-related crimes.",
        "keywords": ["economic crimes", "corruption", "smuggling"],
        "files": {"ar": None, "en": "data/raw/criminal-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_8_2007_TRADEMARK",
        "title_en": "Trademark Law",
        "title_ar": "قانون العلامات التجارية",
        "law_number": "8", "year": 2007, "domain": "intellectual_property", "status": "in_force",
        "reference": "Law 8/2007",
        "date_of_promulgation": "Approved March 6, 2007; promulgated March 12, 2007",
        "relevant_provisions": "Trademark valid 10 years renewable. Good-faith registration cannot be challenged after 5 years.",
        "related_legislation": "Overtakes trademark provisions in Legislative Decree 47/1946.",
        "keywords": ["trademark", "intellectual property"],
        "files": {"ar": None, "en": "data/raw/intellectual-property-law_en"},
    },
    {
        "canonical_id": "SYR_DECREE_62_2013_COPYRIGHT",
        "title_en": "Copyright Law",
        "title_ar": "قانون حق المؤلف",
        "law_number": "62", "year": 2013, "domain": "intellectual_property", "status": "in_force",
        "reference": "Legislative Decree 62/2013",
        "date_of_promulgation": "Promulgated September 16, 2013",
        "relevant_provisions": "Protects moral and economic rights; ~50-year protection after author's death; foreign authors protected under conditions.",
        "related_legislation": "Repeals Copyright Law 12/2001.",
        "keywords": ["copyright", "intellectual property"],
        "files": {"ar": None, "en": "data/raw/intellectual-property-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_16_2021_RIDE_SHARING",
        "title_en": "Ride-Sharing Law",
        "title_ar": "قانون النقل التشاركي",
        "law_number": "16", "year": 2021, "domain": "administrative", "status": "in_force",
        "reference": "Law 16/2021",
        "date_of_promulgation": "Approved March 23, 2021; promulgated April 21, 2021",
        "relevant_provisions": "Uber-style services via licensed companies supervised by Telecommunications Regulatory Authority.",
        "historical_context": "Issued during economic crisis and fuel shortage.",
        "keywords": ["transport", "ride-sharing", "uber"],
        "files": {"ar": None, "en": "data/raw/transport-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_13_2021_CIVIL_STATUS",
        "title_en": "Civil Status Law",
        "title_ar": "قانون الأحوال المدنية",
        "law_number": "13", "year": 2021, "domain": "personal_status", "status": "in_force",
        "reference": "Law 13/2021",
        "date_of_promulgation": "Approved March 1, 2021; promulgated March 25, 2021",
        "supersedes": "SYR_DECREE_26_2007_CIVIL_STATUS",
        "relevant_provisions": "Electronic civil registry; citizens may register at any center; marriages abroad must comply with foreign law without conflicting with Syrian law.",
        "historical_context": "Modernization after conflict; digital age administrative reform.",
        "keywords": ["civil status", "registry", "births", "marriages"],
        "files": {"ar": None, "en": "data/raw/family-law_en"},
    },
    {
        "canonical_id": "SYR_DECREE_26_2007_CIVIL_STATUS",
        "title_en": "Civil Status Law (repealed)",
        "title_ar": "قانون الأحوال المدنية (ملغى)",
        "law_number": "26", "year": 2007, "domain": "personal_status", "status": "repealed",
        "reference": "Legislative Decree 26/2007",
        "superseded_by": "SYR_LAW_13_2021_CIVIL_STATUS",
        "keywords": ["civil status", "registry"],
        "files": {"ar": None, "en": None},
    },
    {
        "canonical_id": "SYR_LAW_6_2001_LANDLORD_TENANT",
        "title_en": "Landlord and Tenant Law (repealed)",
        "title_ar": "قانون الإيجار (ملغى)",
        "law_number": "6", "year": 2001, "domain": "civil", "status": "repealed",
        "reference": "Law 6/2001",
        "superseded_by": "SYR_LAW_20_2015_LANDLORD_TENANT",
        "keywords": ["landlord", "tenant", "lease"],
        "files": {"ar": None, "en": None},
    },
    {
        "canonical_id": "SYR_LAW_3_2014_ELECTRONIC_COMMERCE",
        "title_en": "Electronic Commerce Law",
        "title_ar": "قانون التجارة الإلكترونية",
        "law_number": "3", "year": 2014, "domain": "commercial", "status": "in_force",
        "reference": "Law 3/2014",
        "date_of_promulgation": "Approved March 4, 2014; promulgated March 11, 2014",
        "relevant_provisions": "Encourages commercial transactions using electronic means; agreements may be concluded electronically.",
        "related_legislation": "Builds on Law 4/2009 (electronic signatures). Relates to Legislative Decree 17/2012 (cybercrime).",
        "historical_context": "Enacted during internal conflict to simplify commercial dealings; part of reconstruction plans.",
        "keywords": ["e-commerce", "electronic signatures", "digital transactions"],
        "files": {"ar": None, "en": "data/raw/commercial-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_34_2008_FOREIGN_BUSINESSES",
        "title_en": "Foreign Businesses Law",
        "title_ar": "قانون الأعمال الأجنبية",
        "law_number": "34", "year": 2008, "domain": "commercial", "status": "in_force",
        "reference": "Law 34/2008",
        "date_of_promulgation": "Approved December 18, 2008; promulgated December 24, 2008",
        "relevant_provisions": "Regulates corporate matters, agents and intermediaries; agents must possess Syrian nationality and reside in Syria.",
        "related_legislation": "Read with Commercial Code Law 33/2007 (agents and intermediaries).",
        "historical_context": "Social market economy shift to attract local and foreign investors.",
        "keywords": ["foreign business", "agents", "commercial intermediaries"],
        "files": {"ar": None, "en": "data/raw/company-law_en"},
    },
    {
        "canonical_id": "SYR_DECREE_15_2001_PUBLIC_TRANSACTIONS",
        "title_en": "Public Transactions Law",
        "title_ar": "قانون المعاملات العامة",
        "law_number": "15", "year": 2001, "domain": "commercial", "status": "in_force",
        "reference": "Legislative Decree 15/2001",
        "date_of_promulgation": "Promulgated by President Bashar Al-Assad on July 3, 2001",
        "relevant_provisions": "In dealings with the public sector, most foreign businesses must contract with a commercial agent or establish a branch office.",
        "related_legislation": "Law 34/2008 regulates agencies and foreign entity establishment.",
        "historical_context": "Enacted as Syria gradually liberalized its economy before the social market economy was announced.",
        "keywords": ["public sector", "foreign business", "commercial agent"],
        "files": {"ar": None, "en": "data/raw/commercial-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_42_2006_ANTI_DUMPING",
        "title_en": "Anti-Dumping Law",
        "title_ar": "قانون مكافحة الإغراق",
        "law_number": "42", "year": 2006, "domain": "commercial", "status": "in_force",
        "reference": "Law 42/2006",
        "date_of_promulgation": "Approved October 19, 2006; promulgated October 29, 2006",
        "relevant_provisions": "Establishes Anti-Dumping Committee; permits government action when unusual import supply floods the domestic market.",
        "historical_context": "Protects local producers against unfair foreign competition during social market economy shift.",
        "keywords": ["anti-dumping", "imports", "trade protection"],
        "files": {"ar": None, "en": "data/raw/commercial-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_15_2008_PROPERTY_INVESTMENT",
        "title_en": "Property Investment Law",
        "title_ar": "قانون الاستثمار العقاري",
        "law_number": "15", "year": 2008, "domain": "civil", "status": "in_force",
        "reference": "Law 15/2008",
        "date_of_promulgation": "Approved June 29, 2008; promulgated July 9, 2008",
        "relevant_provisions": "Syrian and foreign investors may invest in real estate; development zones; tax exemptions; capital/profit repatriation; General Commission for Real Estate Development and Investment.",
        "historical_context": "Social market economy shift to attract investors.",
        "keywords": ["real estate investment", "property development"],
        "files": {"ar": None, "en": "data/raw/real-estate-sector_en"},
    },
    {
        "canonical_id": "SYR_DECREE_33_2005_MONEY_LAUNDERING",
        "title_en": "Money Laundering Law",
        "title_ar": "قانون مكافحة غسل الأموال",
        "law_number": "33", "year": 2005, "domain": "criminal", "status": "in_force",
        "reference": "Legislative Decree 33/2005",
        "date_of_promulgation": "Promulgated by President Bashar Al-Assad on May 1, 2005",
        "relevant_provisions": "Anti-money laundering offences aligned with international practices; establishes Anti-Money Laundering Commission with penalty authority.",
        "related_legislation": "Amended by Legislative Decrees 27/2011 and 46/2013.",
        "historical_context": "Enacted during gradual economic liberalization before social market economy announcement.",
        "keywords": ["money laundering", "AML", "financial crime"],
        "files": {"ar": None, "en": "data/raw/finance_en"},
    },
    {
        "canonical_id": "SYR_LAW_8_2021_MICROFINANCE",
        "title_en": "Microfinance Law",
        "title_ar": "قانون التمويل الأصغر",
        "law_number": "8", "year": 2021, "domain": "financial", "status": "in_force",
        "reference": "Law 8/2021",
        "date_of_promulgation": "Approved February 16, 2021; promulgated February 20, 2021",
        "supersedes": "SYR_DECREE_15_2007_MICROFINANCE",
        "relevant_provisions": "Microfinance banks as JSCs; loans up to SYP 30M; foreign participation capped at 49%; minimum capital SYP 5B; five-year tax holiday.",
        "related_legislation": "Subject to Banking Law 28/2001 as amended. Repeals Legislative Decree 15/2007.",
        "historical_context": "Issued during severe economic crisis to finance low-income segments.",
        "keywords": ["microfinance", "banking", "small business loans"],
        "files": {"ar": None, "en": "data/raw/finance_en"},
    },
    {
        "canonical_id": "SYR_DECREE_15_2007_MICROFINANCE",
        "title_en": "Microfinance Law (former, Legislative Decree 15/2007)",
        "title_ar": "قانون التمويل الأصغر (2007 - ملغى)",
        "law_number": "15", "year": 2007, "domain": "financial", "status": "repealed",
        "superseded_by": "SYR_LAW_8_2021_MICROFINANCE",
        "keywords": ["microfinance", "historical"],
        "files": {"ar": None, "en": None},
    },
    {
        "canonical_id": "SYR_LAW_24_2006_FOREIGN_EXCHANGE",
        "title_en": "Foreign Exchange Law",
        "title_ar": "قانون الصرف الأجنبي",
        "law_number": "24", "year": 2006, "domain": "financial", "status": "in_force",
        "reference": "Law 24/2006",
        "date_of_promulgation": "Approved March 20, 2006; promulgated April 24, 2006",
        "relevant_provisions": "Licensed foreign exchange businesses as JSCs or partnerships; foreign participation capped at 25%; minimum capital SYP 200M–2B; financial repatriation permitted.",
        "related_legislation": "Criminal penalties increased by Laws 29/2012, 18/2013, 29/2017.",
        "historical_context": "Social market economy shift.",
        "keywords": ["foreign exchange", "currency", "finance"],
        "files": {"ar": None, "en": "data/raw/finance_en"},
    },
    {
        "canonical_id": "SYR_LAW_5_2017_INSURANCE_COURTS",
        "title_en": "Insurance Courts Law",
        "title_ar": "قانون المحاكم التأمينية",
        "law_number": "5", "year": 2017, "domain": "administrative", "status": "in_force",
        "reference": "Law 5/2017",
        "date_of_promulgation": "Approved February 6, 2017; promulgated February 9, 2017",
        "relevant_provisions": "Civil courts of first instance and appeal in each province with exclusive jurisdiction over insurance disputes.",
        "historical_context": "Enacted during internal conflict to handle substantial insurance policy disputes.",
        "keywords": ["insurance courts", "insurance disputes"],
        "files": {"ar": None, "en": "data/raw/insurance-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_21_2014_BANKING_COURTS",
        "title_en": "Banking Courts Law",
        "title_ar": "قانون المحاكم المصرفية",
        "law_number": "21", "year": 2014, "domain": "financial", "status": "in_force",
        "reference": "Law 21/2014",
        "date_of_promulgation": "Approved November 3, 2014; promulgated November 5, 2014",
        "relevant_provisions": "Courts of first instance and appeal throughout provinces for cases involving banks or financial establishments.",
        "historical_context": "Enacted during internal conflict to handle debt defaults and banking disputes.",
        "keywords": ["banking courts", "financial disputes"],
        "files": {"ar": None, "en": "data/raw/finance_en"},
    },
    {
        "canonical_id": "SYR_LAW_30_2010_LEGAL_PROFESSION",
        "title_en": "Legal Profession Law",
        "title_ar": "قانون مهنة المحاماة",
        "law_number": "30", "year": 2010, "domain": "administrative", "status": "in_force",
        "reference": "Law 30/2010",
        "date_of_promulgation": "Approved June 28, 2010; promulgated July 11, 2010",
        "relevant_provisions": "Conditions for becoming a lawyer and establishing offices; profession mainly restricted to Syrian nationals with exceptions for Arab lawyers.",
        "related_legislation": "Replaces Law 39/1981.",
        "historical_context": "Modernization of legal profession during economic changes.",
        "keywords": ["legal profession", "lawyers", "bar"],
        "files": {"ar": None, "en": "data/raw/court-system_en"},
    },
    {
        "canonical_id": "SYR_LAW_2_2005_PUBLIC_ENTITIES",
        "title_en": "Public Entities Law",
        "title_ar": "قانون المؤسسات العامة",
        "law_number": "2", "year": 2005, "domain": "administrative", "status": "in_force",
        "reference": "Law 2/2005",
        "date_of_promulgation": "Approved December 30, 2004; promulgated January 9, 2005",
        "relevant_provisions": "Governs publicly-owned commercial entities; permits separation of ownership and management for private sector operation.",
        "related_legislation": "Precursor to PPP Law 5/2016.",
        "historical_context": "Restructuring public sector during economic liberalization.",
        "keywords": ["public entities", "state-owned enterprises", "PPP"],
        "files": {"ar": None, "en": "data/raw/public-procurement-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_25_2003_TAX_EVASION",
        "title_en": "Tax Evasion Law",
        "title_ar": "قانون التهرب الضريبي",
        "law_number": "25", "year": 2003, "domain": "tax", "status": "in_force",
        "reference": "Law 25/2003",
        "date_of_promulgation": "Approved November 13, 2003; promulgated November 18, 2003",
        "relevant_provisions": "Fines and imprisonment for tax evasion; enacted alongside lowered tax brackets in Income Tax Law 24/2003.",
        "historical_context": "Part of 2003 taxation reform package.",
        "keywords": ["tax evasion", "penalties"],
        "files": {"ar": None, "en": "data/raw/taxation-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_17_2021_REAL_ESTATE_FEES",
        "title_en": "Real Estate Fees Law",
        "title_ar": "قانون رسوم العقارات",
        "law_number": "17", "year": 2021, "domain": "tax", "status": "in_force",
        "reference": "Law 17/2021",
        "date_of_promulgation": "Approved April 20, 2021; promulgated April 22, 2021",
        "supersedes": "SYR_LAW_429_1948_REAL_ESTATE_FEES",
        "relevant_provisions": "Registration fees based on Ministry of Finance valuations; 5% stamp duty and 10% local administration fee on transaction amounts.",
        "related_legislation": "Repeals Law 429/1948. Complements Real Estate Sales Tax Law 15/2021.",
        "historical_context": "Issued during severe economic crisis to increase revenues.",
        "keywords": ["real estate fees", "stamp duty", "registration"],
        "files": {"ar": None, "en": "data/raw/taxation-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_429_1948_REAL_ESTATE_FEES",
        "title_en": "Real Estate Fees Law (former, Law 429/1948)",
        "title_ar": "قانون رسوم العقارات (429/1948 - ملغى)",
        "law_number": "429", "year": 1948, "domain": "tax", "status": "repealed",
        "superseded_by": "SYR_LAW_17_2021_REAL_ESTATE_FEES",
        "keywords": ["real estate fees", "historical"],
        "files": {"ar": None, "en": None},
    },
    {
        "canonical_id": "SYR_DECREE_11_2015_CONSUMPTION_TAX",
        "title_en": "Consumption Tax Law",
        "title_ar": "قانون الضريبة على الاستهلاك",
        "law_number": "11", "year": 2015, "domain": "tax", "status": "in_force",
        "reference": "Legislative Decree 11/2015",
        "date_of_promulgation": "Promulgated January 28, 2015",
        "relevant_provisions": "Taxes on goods and services 1–20%, up to 60% on automobile sales. Syria has no formal VAT regime.",
        "related_legislation": "Repeals Legislative Decree 61/2004.",
        "historical_context": "Enacted during internal conflict amid economic supply disruptions.",
        "keywords": ["consumption tax", "VAT", "excise"],
        "files": {"ar": None, "en": "data/raw/taxation-law_en"},
    },
    {
        "canonical_id": "SYR_DECREE_56_2004_INHERITANCE_TAX",
        "title_en": "Inheritance Tax Law",
        "title_ar": "قانون ضريبة الميراث",
        "law_number": "56", "year": 2004, "domain": "tax", "status": "in_force",
        "reference": "Legislative Decree 56/2004",
        "date_of_promulgation": "Promulgated September 6, 2004",
        "relevant_provisions": "Applies to inheritance, wills and donations; rates 6.9–75%, theoretically up to 200%.",
        "related_legislation": "Repeals Legislative Decree 101/1952.",
        "historical_context": "Part of 2003 taxation reforms.",
        "keywords": ["inheritance tax", "estate tax", "donations"],
        "files": {"ar": None, "en": "data/raw/taxation-law_en"},
    },
    {
        "canonical_id": "SYR_DECREE_44_2005_STAMP_DUTY",
        "title_en": "Stamp Duty Law",
        "title_ar": "قانون رسم الطابع",
        "law_number": "44", "year": 2005, "domain": "tax", "status": "in_force",
        "reference": "Legislative Decree 44/2005",
        "date_of_promulgation": "Promulgated May 6, 2005",
        "relevant_provisions": "Stamp duty rates 0.4–0.7%.",
        "related_legislation": "Amended by Legislative Decree 49/2006.",
        "historical_context": "Part of 2003 taxation reforms.",
        "keywords": ["stamp duty", "tax"],
        "files": {"ar": None, "en": "data/raw/taxation-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_56_2004_AGRICULTURAL_RELATIONS",
        "title_en": "Agricultural Relations Law",
        "title_ar": "قانون العلاقات الزراعية",
        "law_number": "56", "year": 2004, "domain": "labor", "status": "in_force",
        "reference": "Law 56/2004",
        "date_of_promulgation": "Approved December 22, 2004; promulgated December 29, 2004",
        "relevant_provisions": "Regulates farmland investments; employment contracts in agricultural sector; share-cropping structures.",
        "related_legislation": "Repeals Law 134/1958. Governs agricultural employment excluded from Labor Law 17/2010.",
        "historical_context": "Economic liberalization before social market economy announcement.",
        "keywords": ["agriculture", "farmland", "share-cropping"],
        "files": {"ar": None, "en": "data/raw/employment-law_en"},
    },
    {
        "canonical_id": "SYR_LAW_50_2004_PUBLIC_EMPLOYMENT",
        "title_en": "Public Employment Law",
        "title_ar": "قانون العمل في القطاع العام",
        "law_number": "50", "year": 2004, "domain": "labor", "status": "in_force",
        "reference": "Law 50/2004",
        "date_of_promulgation": "Approved December 5, 2004; promulgated December 6, 2004",
        "relevant_provisions": "Governs public sector employment; five employee categories with different pay scales.",
        "related_legislation": "Repeals Law 1/1985. Public sector excluded from Labor Law 17/2010.",
        "historical_context": "Public sector restructuring including halt to expansion.",
        "keywords": ["public employment", "civil service"],
        "files": {"ar": None, "en": "data/raw/employment-law_en"},
    },
]


def _descriptive_patch(patch: dict) -> dict:
    return {k: v for k, v in patch.items() if k not in METADATA_FIELDS}


def main():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    by_id = {d["canonical_id"]: d for d in data["documents"]}

    for cid, patch in PATCHES.items():
        if cid in by_id:
            by_id[cid] = merge_doc(by_id[cid], _descriptive_patch(patch))

    for old_id, fix in FIXES.items():
        if old_id not in by_id:
            continue
        doc = by_id.pop(old_id)
        fix_copy = dict(fix)
        new_id = fix_copy.pop("canonical_id", old_id)
        doc = merge_doc(doc, _descriptive_patch(fix_copy))
        doc["canonical_id"] = new_id
        by_id[new_id] = doc

    for doc in NEW_DOCS:
        cid = doc["canonical_id"]
        if cid not in by_id:
            by_id[cid] = _descriptive_patch(doc)

    for doc in by_id.values():
        enrich_metadata(doc, by_id)

    for cid, patch in PATCHES.items():
        if cid in by_id:
            apply_metadata_patch(by_id[cid], patch)

    for fix in FIXES.values():
        new_id = fix.get("canonical_id")
        if new_id and new_id in by_id:
            apply_metadata_patch(by_id[new_id], fix)

    for doc in NEW_DOCS:
        cid = doc["canonical_id"]
        if cid in by_id:
            apply_metadata_patch(by_id[cid], doc)

    schema = data.setdefault("_schema", {})
    schema["optional_parliament_fields"] = {
        "_doc": "Flat English register fields aligned with parliament.gov.sy. Auto-populated by scripts/expand_manifest.py.",
        "instrument_type": "Law | Legislative Decree | Decree | ...",
        "instrument_type_code": "Mode code (1–7)",
        "issuing_authority": "e.g. Presidency of the Republic",
        "issuing_authority_code": "Dep code (9–20)",
        "legislative_term": "English legislative term label",
        "legislative_term_id": "RID code",
        "category": "English taxonomy label",
        "category_code": "Service code",
        "validity": "Law Effective | Law Unenforced | Law Modified | Warning",
        "promulgation_date": "ISO YYYY-MM-DD",
        "title_official_en": "Formal English title, e.g. Legislative Decree 84/1949 — Civil Code",
    }
    schema["optional_classification_fields"] = {
        "_doc": "NATLEX-style classification (English). Auto-populated by scripts/expand_manifest.py.",
        "scope": "National | International | European Union",
        "type_of_text": "Constitution | Law | Regulation, Decree, Ordinance | International agreement | Miscellaneous",
        "subject_classification": "e.g. Constitutional law, Criminal and penal law",
        "subject_classification_code": "ILO NATLEX code, e.g. 01.01",
        "adopted_date": "ISO YYYY-MM-DD (date of text)",
        "entry_into_force_date": "ISO YYYY-MM-DD or YYYY-MM",
        "end_of_application_date": "ISO YYYY-MM-DD or YYYY-MM",
        "application_note": "e.g. Five year transition period",
        "repealed_text_reference": "e.g. 2012-02-26 (SYR_CONSTITUTION_2012) The Syrian Arab Republic Constitution of 2012.",
    }

    data["documents"] = sorted(by_id.values(), key=lambda d: d["canonical_id"])
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with_metadata = sum(1 for d in data["documents"] if d.get("type_of_text"))
    print(f"Manifest updated: {len(data['documents'])} documents ({with_metadata} with full metadata)")


if __name__ == "__main__":
    main()
