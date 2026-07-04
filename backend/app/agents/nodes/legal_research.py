# backend/app/agents/nodes/legal_research.py

import os
import json
from app.rag.db_client import qdrant_search, qdrant_search_documents, qdrant_search_document
import re
import urllib.request
from langchain_core.messages import AIMessage, SystemMessage, HumanMessage
from ..state import AgentState
from ..llm import get_llm
from ..utils import memory_preamble, provision_citation, amendment_banner, sanitize_output_language, normalize_law_references
from app.rag.query_rewrite import rewrite_query
from app.rag.query_normalize import normalize_query
from app.rag.intent_router import (
    should_use_catalog,
    resolve_catalog_scope,
    collect_catalog_entries,
    format_catalog_context,
    catalog_priority_document_ids,
)
from app.rag.reranker import rerank_hits
from app.rag.citations import sanitize_article_citations, _PLACEHOLDER_EN
from app.rag.translation_quality import assess_translation_quality
from app.rag.case_law import (
    retrieve_case_law,
    merge_statute_and_case_hits,
    resolve_subject_area,
    case_law_citation,
    should_retrieve_case_law,
)
from app.rag.intent_router import resolve_named_law, resolve_thematic_hint, expand_document_ids
from app.rag.intent_router import resolve_law_discovery
from app.rag.official_sources import retrieve_official_sources

print(">>> [LEGAL RESEARCH] Initializing General Corpus RAG + LLM Agent...")

_llm = get_llm(temperature=0.0)
_RERANK_LIMIT = int(os.getenv("RAG_RERANK_LIMIT", "5"))
_RERANK_CANDIDATE_LIMIT = int(os.getenv("RAG_RERANK_CANDIDATE_LIMIT", "10"))
_CONTEXT_LIMIT = int(os.getenv("RAG_CONTEXT_LIMIT", "5"))
_STATUTE_CONTEXT_LIMIT = int(os.getenv("RAG_STATUTE_CONTEXT_LIMIT", "4"))
_MIN_VECTOR_SCORE = float(os.getenv("RAG_MIN_VECTOR_SCORE", "0.38"))
_MIN_RERANK_SCORE = float(os.getenv("RAG_MIN_RERANK_SCORE", "0.12"))
_MIN_TITLE_SCORE = float(os.getenv("RAG_MIN_TITLE_SCORE", "3.0"))
_MIN_VECTOR_TITLE_FLOOR = float(os.getenv("RAG_MIN_VECTOR_TITLE_FLOOR", "0.5"))
_DOMAIN_VECTOR_FLOOR    = float(os.getenv("RAG_DOMAIN_VECTOR_FLOOR", "0.45"))

_DOMAIN_KEYWORDS = {
    "criminal": ["crime", "penal", "punish", "felony", "جريمة", "عقوبة", "جزائي","تهرب", "غش", "تزوير", "احتيال"],
    "civil": ["contract", "obligation", "property", "tort", "عقد", "التزام", "ملكية", "مدني"],
    "labor": ["employee", "worker", "wage", "labor", "dismissal", "عامل", "أجر", "عمل"],
    "personal_status": ["marriage", "divorce", "inheritance", "custody", "زواج", "طلاق", "إرث", "حضانة"],
    "commercial": ["company", "merchant", "trade", "bankruptcy", "شركة", "تاجر", "تجاري", "إفلاس"],
    "tax": ["tax", "customs", "duty", "ضريبة", "جمارك", "رسم","تهرب ضريبي", "تهرب"],
    "constitutional": ["constitution", "election", "rights", "دستور", "انتخاب", "حقوق"],
    "administrative": ["administrative", "ministry", "license", "إداري", "وزارة", "ترخيص"],
    "investment": ["investment", "investor", "sia", "استثمار", "مستثمر"],
}

_TOPIC_DOC_ALIASES: dict[str, list[str]] = {
    "SYR_LAW_11_2011_FOREIGN_OWNERSHIP": [
        "الملكية الأجنبية",
        "الملكية الاجنبية",
        "ملكية أجنبية",
        "ملكية اجنبية",
        "تملك الأجانب",
        "تملك غير السوريين",
        "تملك الأجانب للعقارات",
        "تملك عقار لغير السوريين",
        "foreign ownership",
        "foreign real estate ownership",
        "foreign property ownership",
        "foreign ownership of real estate",
        "foreign ownership of property",
    ],
    "SYR_DECREE_99_2011": [
        "الجمعيات السكنية",
        "الجمعيات السكنيه",
        "جمعيات سكنية",
        "جمعيات سكنيه",
        "التعاون السكني",
        "housing association",
        "housing associations",
        "housing cooperative",
        "residential cooperative",
        "decree 99",
        "decree 99/2011",
        "decree 99 of 2011",
        "المرسوم 99",
        "المرسوم 99 لعام 2011",
        "المرسوم رقم 99 لعام 2011",
        "المرسوم التشريعي رقم 99 لعام 2011",
    ],
    "SYR_LAW_359_1947_EVIDENCE": [
        "evidence law",
        "law of evidence",
        "evidence code",
        "قانون البينات",
        "البينات",
        "الإثبات",
        "اثبات",
        "law 359/1947",
        "359/1947",
    ],
    "SYR_LAW_4_2008_ARBITRATION": [
        "arbitration law",
        "law 4/2008",
        "4/2008",
        "التحكيم",
        "تحكيم",
        "arbitration",
    ],
    "SYR_LAW_29_2011_COMPANIES": [
        "قانون الشركات",
        "قانون شركات",
        "companies law",
        "company law",
        "legislative decree 29/2011",
        "29/2011",
    ],
    "SYR_LAW_42_2006_ANTI_DUMPING": [
        "قانون مكافحة الإغراق",
        "مكافحة الإغراق",
        "مكافحة الاغراق",
        "anti-dumping",
        "anti dumping",
        "law 42/2006",
        "42/2006",
    ],
    "SYR_LAW_41_2004": [
        "قانون الحدود",
        "قانون المناطق الحدودية",
        "قانون تحديد المناطق الحدودية",
        "border law",
        "border areas",
        "law 41/2004",
        "41/2004",
        "المناطق الحدودية",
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
    ],
    "SYR_LAW_25_2003_TAX_EVASION": [
    "التهرب الضريبي",
    "مكافحة التهرب الضريبي",
    "قانون التهرب الضريبي",
    "عقوبة التهرب الضريبي",
    "tax evasion",
    "tax evasion law",
    "anti tax evasion",
    "law 25/2003",
    "25/2003",
],
"SYR_LAW_24_2003_INCOME_TAX": [
    "ضريبة الدخل",
    "قانون ضريبة الدخل",
    "income tax",
    "income tax law",
    "law 24/2003",
    "24/2003",
],

}

_TOPIC_LAW_HINTS: dict[str, str] = {
    "SYR_LAW_11_2011_FOREIGN_OWNERSHIP": "Law 11/2011",
    "SYR_DECREE_99_2011": "Decree 99/2011",
    "SYR_LAW_359_1947_EVIDENCE": "Law 359/1947",
    "SYR_LAW_4_2008_ARBITRATION": "Law 4/2008",
    "SYR_LAW_29_2011_COMPANIES": "Legislative Decree 29/2011",
    "SYR_DECREE_29_2011": "Legislative Decree 29/2011",
    "SYR_LAW_42_2006_ANTI_DUMPING": "Law 42/2006",
    "SYR_LAW_41_2004": "Law 41/2004",
    "SYR_DECREE_18_1971": "Legislative Decree 18/1971",
    "SYR_LAW_25_2003_TAX_EVASION": "Law 25/2003",
    "SYR_LAW_24_2003_INCOME_TAX": "Law 24/2003",
}

_TOPIC_DEPRIORITIZE: dict[str, set[str]] = {
    "SYR_LAW_11_2011_FOREIGN_OWNERSHIP": {"SYR_LAW_11_2008"},
    "SYR_DECREE_99_2011": {"SYR_LAW_13_1981", "SYR_LAW_84_1949_CIVIL"},
}

_FOLLOWUP_MARKERS = (
    "طابو", "tabu", "title deed",
    "وراث", "ورث", "inherit",
    "إجراء", "اجراء", "procedure",
    "المالك", "owner", "heir", "ورثة",
    "استثمار", "مستثمر", "مشروع", "ترخيص", "إعفاء", "ضريب", "جمرك", "رسم", "حوافز", "ملكية", "تمويل", "أرباح", "حساب", "مصرف", "حوكمة",
    "invest", "project", "license", "exempt", "tax", "customs", "incentive", "ownership", "finance", "profit", "share", "capital", "bank", "governance",
    "tax evasion", "tax penalty","تهرب","ضريب", "ضريبة", "مكافحة التهرب", 
)


def _match_topic_in_text(text: str) -> str | None:
    if not text:
        return None
    q = text.lower().strip()
    for doc_id, phrases in _TOPIC_DOC_ALIASES.items():
        for phrase in phrases:
            if phrase.lower() in q or phrase in text:
                return doc_id
    if re.search(r"foreign\s+ownership", q):
        return "SYR_LAW_11_2011_FOREIGN_OWNERSHIP"
    if re.search(r"housing\s+(association|cooperative)", q):
        return "SYR_DECREE_99_2011"
    if re.search(r"arbitration", q) or "تحكيم" in text or "التحكيم" in text:
        return "SYR_LAW_4_2008_ARBITRATION"
    if re.search(r"evidence\s+(law|code)", q) or any(k in text for k in ("البينات", "الإثبات", "قانون البينات")):
        return "SYR_LAW_359_1947_EVIDENCE"
    return None


def _looks_like_followup(query: str) -> bool:
    q = query.lower()
    return any(m in q or m in query for m in _FOLLOWUP_MARKERS)


def _resolve_topic_document(
    query: str,
    messages: list,
    memory_context: str = "",
    active_document_id: str | None = None,
) -> str | None:
    named = resolve_named_law(query)
    if named:
        return named["document_id"]

    discovered = resolve_law_discovery(query)
    if discovered:
        return discovered["document_id"]

    topic = _match_topic_in_text(query)
    if topic:
        return topic

    if _looks_like_followup(query):
        for msg in reversed(list(messages)[:-1]):
            if getattr(msg, "type", None) == "human":
                topic = _match_topic_in_text(getattr(msg, "content", "") or "")
                if topic:
                    return topic
        if memory_context:
            topic = _match_topic_in_text(memory_context)
            if topic:
                return topic
        if active_document_id:
            return active_document_id

    return None


_LAW_REF_RE = re.compile(
    r"(?:law|legislative decree|decree|قانون|مرسوم)\s*(\d+)\s*/\s*(\d{4})",
    re.IGNORECASE,
)

_SYSTEM_EN = """You are a Syrian legal research specialist covering the full national corpus
(civil, criminal, commercial, labor, personal status, tax, administrative, constitutional law, etc.).

Rules:
- Answer using ONLY the legal provisions supplied below.
- Begin substantive answers with: "Under Syrian legislation,"
- Cite every claim with the law title and number/year. Cite an article number ONLY if it appears in the supplied text.
- If the user asks about a named law, treat the matching title/reference as the PRIMARY authority.
- If a provision carries an amendment warning (⚠️) or effective date (🗓️), reproduce that flag next to the claim.
- If the provisions do not answer the question, say so explicitly — never invent rules.
- Do NOT invent article numbers.
- When official gazette or decree blocks appear, treat them as primary for post-2024 instruments; distinguish from older parliament PDF statutes.
- If Arabic GA principles are supplied, cite them directly with the judgment number.
- If only English GA principles are supplied for an Arabic answer, explain them in Arabic and cite the judgment number; note the principle text is English-only from SYRIA.LAW.
- Each supplied block begins with [Law Title, Art. N] or (overview). Cite an article ONLY for rules stated in that same block's text — never map overview/summary facts to a numbered article.
- Do not add ⚠️ or 🗓️ unless that exact flag appears on the block you cite.
- When Arabic source blocks are marked (Arabic source), summarize them in English and cover each substantive block.
- Format with markdown headers and bullet points. Be precise and neutral."""

_SYSTEM_AR = """أنت متخصص في البحث القانوني السوري وتغطي كامل المنظومة التشريعية.

القواعد:
- أجب باستخدام النصوص القانونية المرفقة فقط.
- ابدأ الإجابة الجوهرية بـ: «وفقاً للتشريعات السورية،»
- وثّق كل معلومة باسم القانون ورقمه/سنته. استشهد برقم المادة فقط إذا ورد صراحةً في النص المرفق.
- إذا سُئلت عن قانون مُسمّى، فاجعل القانون المطابق للاسم أو المرجع هو المصدر الأساسي.
- إذا حمل النص تحذير تعديل (⚠️) أو تاريخ نفاذ (🗓️) فأظهر ذلك بجانب اعتمادك عليه.
- إذا لم تغطِّ النصوص السؤال، فوضّح ذلك صراحةً — لا تخترع أحكاماً.
- لا تختلق أرقام مواد.
- عند ظهور نصوص (حكم الجمعية العامة) فهي jurisprudence وليست مواد قانونية — ميّز بينهما.
- إذا وُجد مبدأ GA بالعربية، استشهد به مباشرة مع رقم الحكم.
- إذا وُجدت مبادئ GA بالإنجليزية فقط، اشرحها بالعربية مع ذكر رقم الحكم وبيّن أن النص المصدر إنجليزي من SYRIA.LAW.
- انسخ صيغة الاستشهاد من رأس كل نص مرفق حرفياً (مثل: المرسوم التشريعي رقم 99 لعام 2011، المادة 14). لا تختصر السنة ولا تستخدم Art.
- يبدأ كل نص مرفق بـ [اسم القانون، المادة N] أو (overview). استشهد برقم المادة فقط للأحكام الواردة في نفس ذلك النص — لا تنسب معلومات الملخص إلى مادة مرقّمة.
- لا تضف ⚠️ أو 🗓️ إلا إذا ظهر الرمز نفسه على النص الذي تستشهد به.
- استخدم عناوين وقوائم نقطية بتنسيق markdown، وكن دقيقاً ومحايداً.
- أجب بالعربية فقط. ممنوع استخدام الصينية أو الإنجليزية أو أي لغة أخرى."""

_CATALOG_SYSTEM_EN = """You are a Syrian legal catalog specialist.

Rules:
- The user asked for a LIST or BRIEF SUMMARY of relevant laws/decrees (marsooms).
- Use the legislation INDEX supplied below (SYRIA.LAW summaries).
- Begin with: "Under Syrian legislation,"
- Produce a numbered list: **Law/Decree title (reference)** — one-line summary each.
- If eligibility/restriction notes appear in the index (foreign ownership, non-Syrian, prohibited sectors), add a short **Key rules** subsection.
- Do NOT invent laws not in the index. If the index is incomplete, say so.
- Distinguish laws (قوانين) from legislative decrees (مراسيم تشريعية) when the reference shows it.
- Be concise; this is a catalog answer, not a full legal opinion."""

_CATALOG_SYSTEM_AR = """أنت متخصص في فهرسة التشريعات السورية.

القواعد:
- المستخدم يطلب **قائمة** أو **ملخصاً موجزاً** للقوانين/المراسيم ذات الصلة.
- استخدم **فهرس التشريعات** المرفق (ملخصات SYRIA.LAW).
- ابدأ بـ: «وفقاً للتشريعات السورية،»
- قدّم قائمة مرقّمة: **اسم القانون/المرسوم (المرجع)** — سطر واحد لكل تشريع.
- إذا وُجدت قواعد عن الأجانب/غير السوريين أو قطاعات مقيدة في الفهرس، أضف فقرة **قواعد أساسية** مختصرة.
- لا تخترع تشريعات غير موجودة في الفهرس. إذا كان الفهرس ناقصاً، قل ذلك صراحة.
- ميّز بين القانون والمرسوم التشريعي عندما يظهر في المرجع.
- كن موجزاً — هذه إجابة فهرسية وليست رأياً قانونياً مفصلاً."""


def _rewrite_enabled() -> bool:
    return os.getenv("RAG_ENABLE_REWRITE", "true").lower() not in ("0", "false", "no")


def _detect_domain(query: str) -> str | None:
    q = normalize_query(query).lower()
    scores = {}
    for domain, kws in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw.lower() in q)
        if hits:
            scores[domain] = hits
    if not scores:
        return None
    return max(scores, key=scores.get)











def _title_match_score(
    query: str,
    payload: dict,
    law_hint: str | None = None,
    topic_doc: str | None = None,
) -> float:
    q = query.lower().strip()
    q_core = re.sub(r"\b(law|code|act|decree|legislation)\b", "", q, flags=re.I).strip()
    title_en = (payload.get("title_en") or "").lower()
    title_ar = payload.get("title_ar") or ""
    ref = (payload.get("reference") or "").lower()
    keywords = [k.lower() for k in (payload.get("keywords") or [])]
    topics = [t.lower() for t in (payload.get("topics") or [])]
    score = 0.0

    if law_hint:
        hint = law_hint.lower()
        if hint in title_en or hint in ref or hint in (title_ar or ""):
            score += 6.0
        else:
            # Token check for law_hint
            h_words = [w for w in re.split(r"\s+", hint) if len(w) >= 3 and w not in ("قانون", "مرسوم", "قرار", "تشريعي", "المرسوم", "التشريعي", "law", "decree", "code", "act")]
            if h_words:
                matches = sum(1 for w in h_words if w in title_en or w in ref or w in title_ar.lower())
                if matches / len(h_words) >= 0.5:
                    score += 4.0
        hm = _LAW_REF_RE.search(law_hint)
        if hm and str(payload.get("law_number", "")) == hm.group(1) and str(payload.get("year", "")) == hm.group(2):
            score += 7.0

    if title_en:
        if q == title_en or q_core == title_en:
            score += 8.0
        elif q in title_en or title_en in q or (q_core and q_core in title_en):
            score += 5.0
        else:
            # Generalized English token matching
            q_words = [w for w in re.findall(r"[a-z]{3,}", q) if w not in ("law", "decree", "code", "act", "legislation", "share", "all", "details", "about", "show", "list")]
            if q_words:
                matches = sum(1 for w in q_words if w in title_en)
                if matches / len(q_words) >= 0.5:
                    score += 4.0

    if title_ar:
        if query.strip() in title_ar or title_ar in query:
            score += 6.0
        else:
            # Generalized Arabic token matching
            q_words = [w for w in re.findall(r"[\u0600-\u06FF]{3,}", q) if w not in ("قانون", "مرسوم", "قرار", "تشريعي", "جميع", "تفاصيل", "شارك", "المرسوم", "التشريعي")]
            if q_words:
                matches = sum(1 for w in q_words if w in title_ar)
                if matches / len(q_words) >= 0.5:
                    score += 4.0

    if ref and (ref in q or q in ref):
        score += 4.0

    m = _LAW_REF_RE.search(query)
    if m:
        num, year = m.group(1), m.group(2)
        if str(payload.get("law_number", "")) == num and str(payload.get("year", "")) == year:
            score += 7.0

    for kw in keywords + topics:
        if kw and (kw in q or q in kw):
            score += 1.5

    for doc_id, phrases in _TOPIC_DOC_ALIASES.items():
        if payload.get("document_id") == doc_id and any(p in query or p.lower() in q for p in phrases):
            score += 7.0
            break

    if "ملكية" in query and "أجنب" in query:
        if payload.get("document_id") == "SYR_LAW_11_2011_FOREIGN_OWNERSHIP":
            score += 6.0
        elif "أجنب" in title_ar or "غير السوري" in title_ar:
            score += 1.5

    if topic_doc:
        if payload.get("document_id") == topic_doc:
            score += 10.0
        for dep in _TOPIC_DEPRIORITIZE.get(topic_doc, ()):
            if payload.get("document_id") == dep:
                score -= 8.0

    if payload.get("article_number") == "overview":
        score += 0.75

    return score


def _merge_and_rank(
    original_query: str,
    search_query: str,
    law_hint: str | None,
    topic_doc: str | None,
    *hit_lists: list,
) -> list:
    seen: set[tuple] = set()
    merged = []
    for hits in hit_lists:
        for hit in hits:
            p = hit.get("payload", {})
            key = (p.get("document_id"), str(p.get("article_number")))
            if key in seen:
                continue
            seen.add(key)
            ranked = dict(hit)
            title_score = max(
                _title_match_score(original_query, p, law_hint, topic_doc),
                _title_match_score(search_query, p, law_hint, topic_doc),
            )
            ranked["_title"] = title_score
            ranked["_vector"] = float(hit.get("score", 0))
            ranked["_rank"] = ranked["_vector"] + title_score
            merged.append(ranked)
    merged.sort(key=lambda h: h["_rank"], reverse=True)
    return merged


def _focus_results(ranked: list) -> list:
    if len(ranked) < 2:
        return ranked
    top, second = ranked[0], ranked[1]
    if top["_title"] >= 5.0 or top["_rank"] - second["_rank"] >= 3.0:
        doc_id = top.get("payload", {}).get("document_id")
        focused = [h for h in ranked if h.get("payload", {}).get("document_id") == doc_id]
        if focused:
            return focused
    return ranked


def _passes_retrieval_gate(top: dict, *, topic_locked: bool = False, domain: str | None = None) -> bool:
    if topic_locked and top.get("_vector", 0) >= 0.20:
        return True
    if top.get("_title", 0) >= _MIN_TITLE_SCORE:
        return True
    if top.get("_vector", 0) >= _MIN_VECTOR_SCORE and top.get("_title", 0) >= _MIN_VECTOR_TITLE_FLOOR:
        return True
    rerank = top.get("_rerank", -999)
    if rerank >= max(_MIN_RERANK_SCORE, 0.20):
        return True
    if rerank >= _MIN_RERANK_SCORE and top.get("_title", 0) >= 3.0:
        return True
    if domain and top.get("_vector", 0) >= _DOMAIN_VECTOR_FLOOR:
        return True
    return False


def _is_company_query(text: str) -> bool:
    q = text.lower()
    return any(m in text or m in q for m in ("شركات", "شركة", "companies law", "company law", "companies"))


def _is_housing_query(text: str) -> bool:
    q = text.lower()
    markers = (
        "سكن", "سكني", "جمعيات", "تعاون", "housing", "cooperative", "residential",
    )
    return any(m in text or m in q for m in markers)


def _dedupe_hits(hits: list) -> list:
    seen: set[tuple] = set()
    out = []
    for hit in hits:
        p = hit.get("payload", {})
        key = (p.get("document_id"), str(p.get("article_number")))
        if key in seen:
            continue
        seen.add(key)
        out.append(hit)
    return out


def _retrieve(
    original_query: str,
    search_query: str,
    vector: list,
    domain: str | None,
    law_hint: str | None,
    topic_doc: str | None,
    thematic_hint: dict | None = None,
) -> list:
    hint_ids = expand_document_ids(thematic_hint.get("canonical_ids") or []) if thematic_hint else []

    if topic_doc:
        search_ids = expand_document_ids([topic_doc])
        article_hits = qdrant_search_documents(vector, search_ids, overview_only=False)
        overview_hits = qdrant_search_documents(vector, search_ids, overview_only=True, limit=10)
        print(f">>> [LEGAL RESEARCH] Document-scoped search: {topic_doc} (+{len(search_ids) - 1} alias)")
    else:
        article_hits = qdrant_search(vector, domain, overview_only=False)
        overview_hits = qdrant_search(vector, domain, overview_only=True, limit=10)

        if hint_ids:
            hint_articles = qdrant_search_documents(
                vector, hint_ids, overview_only=False, limit=_SEARCH_LIMIT,
            )
            hint_overviews = qdrant_search_documents(
                vector, hint_ids, overview_only=True, limit=min(15, len(hint_ids) + 3),
            )
            article_hits = _dedupe_hits(hint_articles + article_hits)
            overview_hits = _dedupe_hits(hint_overviews + overview_hits)
            label = thematic_hint.get("issue_area") if thematic_hint else "hint"
            print(
                f">>> [LEGAL RESEARCH] Thematic hint ({label}): boosted {len(hint_ids)} law(s), "
                f"{len(hint_articles)} article + {len(hint_overviews)} overview hits"
            )

        if domain and not article_hits and not overview_hits:
            print(">>> [LEGAL RESEARCH] No domain hits — retrying corpus-wide.")
            article_hits = qdrant_search(vector, None, overview_only=False)
            overview_hits = qdrant_search(vector, None, overview_only=True, limit=10)

    merged = _focus_results(
        _merge_and_rank(original_query, search_query, law_hint, topic_doc, overview_hits, article_hits)
    )

    if hint_ids and not topic_doc:
        allowed = set(hint_ids)
        for row in merged:
            if row.get("payload", {}).get("document_id") in allowed:
                row["_title"] = row.get("_title", 0) + 5.0
                row["_rank"] = row.get("_vector", 0) + row["_title"]
        merged.sort(key=lambda h: h.get("_rank", 0), reverse=True)

    if _is_company_query(original_query) and not _is_housing_query(original_query):
        filtered = [
            h for h in merged
            if h.get("payload", {}).get("document_id") != "SYR_DECREE_99_2011"
        ]
        if filtered:
            merged = filtered

    if topic_doc:
        search_ids = set(expand_document_ids([topic_doc]))
        locked = [h for h in merged if h.get("payload", {}).get("document_id") in search_ids]
        if locked:
            print(f">>> [LEGAL RESEARCH] Topic lock: {topic_doc} ({len(locked)} hits)")
            merged = locked

    if not merged:
        return []

    if topic_doc:
        # For topic-locked search, use the cross-encoder to sort the small document pool (up to 30 chunks)
        # for maximum retrieval precision.
        candidates = merged[:30]
        reranked = rerank_hits(original_query, candidates, top_k=_RERANK_LIMIT)
    else:
        candidates = merged[:_RERANK_CANDIDATE_LIMIT]
        reranked = rerank_hits(original_query, candidates, top_k=_RERANK_LIMIT)
    if not reranked:
        return []

    top = reranked[0]
    if not _passes_retrieval_gate(top, topic_locked=bool(topic_doc), domain=domain):
        print(
            f">>> [LEGAL RESEARCH] Below retrieval threshold "
            f"(vec={top.get('_vector', 0):.3f}, title={top.get('_title', 0):.3f}, "
            f"rerank={top.get('_rerank', 0):.3f})"
        )
        return []

    p = top.get("payload", {})
    print(
        f">>> [LEGAL RESEARCH] Top hit: {p.get('document_id')} "
        f"({p.get('title_en') or p.get('title_ar', '')[:40]}) "
        f"rerank={top.get('_rerank', 0):.3f}"
    )
    final = reranked[:_STATUTE_CONTEXT_LIMIT]
    if topic_doc and not any(
        h.get("payload", {}).get("article_number") == "overview" for h in final
    ):
        for h in merged:
            pl = h.get("payload", {})
            if pl.get("document_id") == topic_doc and pl.get("article_number") == "overview":
                final = [h] + final[: _STATUTE_CONTEXT_LIMIT - 1]
                print(">>> [LEGAL RESEARCH] Injected overview chunk for topic query.")
                break
    return final


def _build_context(results: list, lang: str) -> str:
    parts = []
    ordered = sorted(
        results,
        key=lambda h: (
            0 if h.get("payload", {}).get("document_type") == "case_law" else 1,
            0 if h.get("payload", {}).get("article_number") == "overview" else 1,
        ),
    )
    for hit in ordered:
        p = hit.get("payload", {})
        if p.get("document_type") in ("official_instrument", "official_gazette"):
            title = (p.get("title_ar") or p.get("document_id") or "").strip()
            kind = "مرسوم/قرار رسمي" if lang == "ar" else "official instrument"
            if p.get("document_type") == "official_gazette":
                kind = "الجريدة الرسمية" if lang == "ar" else "official gazette"
            date = p.get("promulgation_date") or ""
            header = f"[{title} — {kind}" + (f", {date}" if date else "") + "]"
            body = (p.get("text_arabic") or "").strip()
            parts.append(f"{header}\n{body}")
            continue

        if p.get("document_type") == "case_law":
            header = f"[{case_law_citation(p, lang)} — GA Cassation judgment]"
            principle_ar = (p.get("principle_ar") or p.get("text_arabic") or "").strip()
            principle_en = (p.get("principle_en") or p.get("text_english") or "").strip()
            if lang == "ar" and principle_ar:
                parts.append(f"{header}\n{principle_ar}")
            elif lang == "ar":
                header += " (مبدأ إنجليزي — ملخص SYRIA.LAW)"
                parts.append(f"{header}\n{principle_en}")
            else:
                parts.append(f"{header}\n{principle_en}")
            continue

        banner = amendment_banner(p, lang)
        header = f"[{provision_citation(p, lang)}]"
        if banner:
            header += f" {banner}"
        ar = (p.get("text_arabic") or "").strip()
        en = (p.get("text_english") or "").strip()
        if lang == "ar":
            body = ar if ar else en
            if body == en and en and not _PLACEHOLDER_EN.search(en):
                header += " (English summary)"
        elif en and not _PLACEHOLDER_EN.search(en):
            body = en
        else:
            body = ar if ar else en
            if ar and lang == "en":
                header += " (Arabic source)"
        parts.append(f"{header}\n{body}")
    return "\n\n".join(parts)


def _empty_message(lang: str) -> str:
    return (
        "لم يتم العثور على نصوص قانونية نشطة تتعلق بهذا الاستفسار في القاعدة التشريعية الحالية."
        if lang == "ar"
        else "No in-force statutory provisions matching this query were found in the corpus."
    )


def _format_results_fallback(results: list, lang: str) -> str:
    header = "### النصوص القانونية ذات الصلة\n\n" if lang == "ar" else "### Relevant Provisions\n\n"
    blocks = []
    for h in results:
        p = h.get("payload", {})
        banner = amendment_banner(p, lang)
        text = (p.get("text_arabic") if lang == "ar" else p.get("text_english")) or ""
        if not text.strip():
            text = p.get("text_english") or p.get("text_arabic") or ""
        line = f"**{provision_citation(p, lang)}**"
        if banner:
            line += f"\n{banner}"
        blocks.append(f"{line}\n{text}")
    return header + "\n\n".join(blocks)


def _fetch_overview_hits(vector: list, document_ids: list[str]) -> list:
    if not document_ids:
        return []
    return qdrant_search_documents(vector, document_ids, overview_only=True, limit=max(6, len(document_ids)))


def _run_catalog_path(
    query: str,
    normalized: str,
    lang: str,
    state: AgentState,
) -> dict | None:
    """Build a catalog list answer from thematic packs; optional overview chunks."""
    if not should_use_catalog(normalized) and not should_use_catalog(query):
        return None

    scope = resolve_catalog_scope(normalized)
    entries = collect_catalog_entries(scope)
    if not entries:
        return None

    print(
        f">>> [LEGAL RESEARCH] Catalog mode: {scope.topic_key} "
        f"({len(entries)} laws, foreign={scope.foreign}, investment={scope.investment})"
    )

    catalog_text = format_catalog_context(scope, entries, lang)
    statute_context = ""
    pseudo_results: list = []

    try:
        from app.memory.embeddings import get_embedder
        vector = get_embedder().encode(normalized).tolist()
        priority_ids = catalog_priority_document_ids(scope, entries)
        overview_hits = _fetch_overview_hits(vector, priority_ids)
        if overview_hits:
            statute_context = _build_context(overview_hits, lang)
            pseudo_results = overview_hits
            print(f">>> [LEGAL RESEARCH] Catalog + {len(overview_hits)} overview chunk(s)")
    except Exception as e:
        print(f">>> [LEGAL RESEARCH] Catalog overview fetch skipped ({e})")

    system = (_CATALOG_SYSTEM_AR if lang == "ar" else _CATALOG_SYSTEM_EN) + memory_preamble(
        state.get("memory_context", "")
    )
    body = catalog_text
    if statute_context:
        label = "نصوص تفصيلية مختارة" if lang == "ar" else "Selected statutory overviews"
        body = f"{catalog_text}\n\n### {label}\n\n{statute_context}"

    user_msg = (
        f"فهرس التشريعات:\n{body}\n\nالسؤال: {query}"
        if lang == "ar"
        else f"Legislation index:\n{body}\n\nQuestion: {query}"
    )

    try:
        response = _llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=user_msg),
        ])
        content = sanitize_output_language(response.content or "", lang)
    except Exception as e:
        print(f">>> [LEGAL RESEARCH] Catalog LLM failed ({e}) — returning index only.")
        content = catalog_text

    active_doc = entries[0].canonical_id if entries else ""

    return {
        "messages": [AIMessage(content=content)],
        "active_node": "Draft Complete",
        "translation_quality": assess_translation_quality(pseudo_results, lang, case_law_relevant=False),
        "active_document_id": active_doc,
    }


def legal_research_node(state: AgentState) -> dict:
    lang = state.get("user_lang", "en")
    query = state["messages"][-1].content
    normalized = normalize_query(query)
    print(f">>> [LEGAL RESEARCH] Query: {query[:80]}...")
    if normalized != query.strip():
        print(f">>> [LEGAL RESEARCH] Normalized: {normalized[:80]}")

    catalog_result = _run_catalog_path(query, normalized, lang, state)
    if catalog_result:
        return catalog_result

    topic_doc = _resolve_topic_document(
        normalized,
        state.get("messages", []),
        state.get("memory_context", ""),
        state.get("active_document_id") or None,
    )
    thematic_hint = resolve_thematic_hint(normalized)
    law_hint = None
    if topic_doc:
        law_hint = _TOPIC_LAW_HINTS.get(topic_doc) or (thematic_hint or {}).get("law_hint")
        search_query = normalized
        print(f">>> [LEGAL RESEARCH] Topic match: {topic_doc}")
    elif thematic_hint and thematic_hint.get("law_hint"):
        law_hint = thematic_hint["law_hint"]
        search_query = normalized
        print(f">>> [LEGAL RESEARCH] Named law hint: {law_hint}")
    elif _rewrite_enabled():
        rewritten = rewrite_query(normalized, lang)
        search_query = rewritten.search_query
        law_hint = rewritten.law_hint or law_hint
    else:
        search_query = normalized

    domain = _detect_domain(search_query)
    if thematic_hint and not topic_doc:
        print(
            f">>> [LEGAL RESEARCH] Thematic hint: "
            f"{thematic_hint.get('issue_area') or thematic_hint.get('mode')} "
            f"({len(thematic_hint.get('canonical_ids') or [])} laws)"
        )
    elif domain and not topic_doc:
        print(f">>> [LEGAL RESEARCH] Domain hint: {domain}")

    results = []
    case_hits: list = []
    try:
        from app.memory.embeddings import get_embedder
        vector = get_embedder().encode(search_query).tolist()
        statutory = _retrieve(normalized, search_query, vector, domain, law_hint, topic_doc, thematic_hint)
        subject_area = resolve_subject_area(normalized, topic_doc)
        if should_retrieve_case_law(normalized, subject_area=subject_area, topic_doc=topic_doc):
            case_hits = retrieve_case_law(
                vector,
                query,
                subject_area=subject_area,
                linked_statute=topic_doc,
            )
        official_hits = retrieve_official_sources(vector, normalized)
        results = merge_statute_and_case_hits(statutory, case_hits + official_hits)
        print(
            f">>> [LEGAL RESEARCH] Final context: {len(results)} chunk(s) "
            f"({len(statutory)} statute + {len(case_hits)} case law + {len(official_hits)} official)."
        )
    except Exception as e:
        print(f">>> [LEGAL RESEARCH] Pipeline failed ({e}).")

    case_law_relevant = bool(case_hits)

    if not results:
        return {
            "messages": [AIMessage(content=_empty_message(lang))],
            "active_node": "Draft Complete",
            "translation_quality": assess_translation_quality([], lang, case_law_relevant=False),
            "active_document_id": state.get("active_document_id", ""),
        }

    context = _build_context(results, lang)
    system = (_SYSTEM_AR if lang == "ar" else _SYSTEM_EN) + memory_preamble(state.get("memory_context", ""))
    user_msg = (
        f"النصوص القانونية:\n{context}\n\nالسؤال: {query}"
        if lang == "ar"
        else f"Legal Provisions:\n{context}\n\nQuestion: {query}"
    )

    try:
        response = _llm.invoke([
            SystemMessage(content=system),
            HumanMessage(content=user_msg),
        ])
        content = normalize_law_references(
            sanitize_output_language(
                sanitize_article_citations(response.content, results, lang),
                lang,
            ),
            results,
            lang,
        )
        if "⚠️" not in context:
            content = content.replace(" (⚠️)", "").replace("⚠️", "")
        if len(content.strip()) < 180:
            print(f">>> [LEGAL RESEARCH] Short LLM answer ({len(content)} chars) — using provision fallback.")
            content = _format_results_fallback(results, lang)
    except Exception as e:
        print(f">>> [LEGAL RESEARCH] LLM failed ({e}), returning raw provisions.")
        content = _format_results_fallback(results, lang)

    active_doc = results[0].get("payload", {}).get("document_id", "") or state.get("active_document_id", "")

    return {
        "messages": [AIMessage(content=content)],
        "active_node": "Draft Complete",
        "translation_quality": assess_translation_quality(results, lang, case_law_relevant=case_law_relevant),
        "active_document_id": active_doc,
    }
