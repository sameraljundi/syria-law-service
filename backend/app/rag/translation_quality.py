# backend/app/rag/translation_quality.py
"""Assess how much retrieved English text is statutory vs summary / machine-derived."""

import re

_PLACEHOLDER_EN = re.compile(r"english translation pending", re.I)

_DISCLAIMERS = {
    "official": {
        "en": "English statutory text was retrieved from the corpus for this answer.",
        "ar": "تم استرجاع نص قانوني إنجليزي من قاعدة البيانات لهذه الإجابة.",
    },
    "partial": {
        "en": (
            "English statutory text is only partially available. "
            "Some provisions rely on Arabic source text or catalog summaries — verify critical points in Arabic."
        ),
        "ar": (
            "النص القانوني الإنجليزي متوفر جزئياً فقط. "
            "بعض الأحكام مستمدة من العربية أو ملخصات الفهرس — تحقق من النقاط الحرجة بالعربية."
        ),
    },
    "summary_only": {
        "en": (
            "English reflects catalog summaries and metadata only. "
            "Article-level statutory English is not available — Arabic text is authoritative."
        ),
        "ar": (
            "الإنجليزية تعكس ملخصات الفهرس فقط. "
            "لا يتوفر نص قانوني إنجليزي على مستوى المواد — النص العربي هو المرجع."
        ),
    },
    "machine": {
        "en": (
            "English is synthesized from Arabic statutory sources and/or catalog summaries. "
            "It is not a certified legal translation — verify against the Arabic original before relying on it."
        ),
        "ar": (
            "الإنجليزية مُولَّدة من النص العربي و/أو ملخصات الفهرس. "
            "ليست ترجمة قانونية معتمدة — تحقق من النص العربي قبل الاعتماد عليها."
        ),
    },
    "not_applicable": {
        "en": None,
        "ar": None,
    },
    "arabic_authoritative": {
        "en": None,
        "ar": None,
    },
    "arabic_with_english_jurisprudence": {
        "en": None,
        "ar": (
            "تتضمن الإجابة مبادئ من أحكام الجمعية العامة لمحكمة النقض "
            "بصيغة إنجليزية (ملخص SYRIA.LAW). النص القانوني العربي للمواد هو المرجع؛ "
            "المبادئ الإنجليزية تُشرح بالعربية ولا تُعد ترجمة رسمية."
        ),
    },
    "arabic_with_machine_jurisprudence": {
        "en": None,
        "ar": (
            "تتضمن الإجابة مبادئ من أحكام الجمعية العامة لمحكمة النقض "
            "مترجمة آلياً من ملخصات SYRIA.LAW الإنجليزية. "
            "النص التشريعي العربي للمواد هو المرجع — تحقق من صياغة المبادئ قبل الاعتماد عليها."
        ),
    },
    "arabic_official_jurisprudence": {
        "en": None,
        "ar": (
            "تتضمن الإجابة مبادئ من أحكام الجمعية العامة لمحكمة النقض "
            "بالعربية من مصدر السوابق القضائية. النص التشريعي للمواد هو المرجع."
        ),
    },
}


def has_statutory_english(payload: dict) -> bool:
    en = (payload.get("text_english") or "").strip()
    return len(en) > 40 and not _PLACEHOLDER_EN.search(en)


def _payloads_from_hits(hits: list) -> list[dict]:
    return [h.get("payload", h) for h in hits if isinstance(h, dict)]


def assess_translation_quality(
    hits: list,
    user_lang: str,
    *,
    case_law_relevant: bool | None = None,
) -> dict:
    """
    Returns translation_quality metadata for API / UI disclaimers.

    Tiers:
      - arabic_authoritative: user asked in Arabic (statutory AR is primary)
      - official: retrieved article chunks include substantive English
      - partial: mix of statutory EN and placeholders / Arabic-only
      - summary_only: only overview/metadata English, no article EN
      - machine: EN answer derived from Arabic chunks (no statutory EN in retrieval)
      - not_applicable: no retrieval context (e.g. non-RAG agent)
    """
    if user_lang == "ar":
        payloads = _payloads_from_hits(hits)
        case_law = [p for p in payloads if p.get("document_type") == "case_law"]
        if case_law_relevant is False:
            case_law = []
        has_ar_principle = any((p.get("principle_ar") or p.get("text_arabic") or "").strip() for p in case_law)
        has_official_ar = any(
            (p.get("principle_ar") or p.get("text_arabic") or "").strip()
            and p.get("translation_tier") == "official"
            for p in case_law
        )
        has_en_only = any(
            (p.get("principle_en") or p.get("text_english") or "").strip()
            and not (p.get("principle_ar") or p.get("text_arabic") or "").strip()
            for p in case_law
        )
        if case_law and has_ar_principle and has_official_ar and not has_en_only:
            tier = "arabic_official_jurisprudence"
            return {
                "tier": tier,
                "statutory_en_ratio": None,
                "chunks_retrieved": len(payloads),
                "case_law_chunks": len(case_law),
                "disclaimer": _DISCLAIMERS[tier]["ar"],
            }
        if case_law and has_ar_principle:
            tier = "arabic_with_machine_jurisprudence"
            return {
                "tier": tier,
                "statutory_en_ratio": None,
                "chunks_retrieved": len(payloads),
                "case_law_chunks": len(case_law),
                "disclaimer": _DISCLAIMERS[tier]["ar"],
            }
        if case_law and has_en_only:
            return {
                "tier": "arabic_with_english_jurisprudence",
                "statutory_en_ratio": None,
                "chunks_retrieved": len(payloads),
                "case_law_chunks": len(case_law),
                "disclaimer": _DISCLAIMERS["arabic_with_english_jurisprudence"]["ar"],
            }
        return {
            "tier": "arabic_authoritative",
            "statutory_en_ratio": None,
            "chunks_retrieved": len(payloads),
            "disclaimer": None,
        }

    payloads = _payloads_from_hits(hits)
    if not payloads:
        return {
            "tier": "not_applicable",
            "statutory_en_ratio": None,
            "chunks_retrieved": 0,
            "disclaimer": None,
        }

    articles = [
        p for p in payloads
        if str(p.get("article_number") or "") not in ("", "overview")
        and not str(p.get("article_number", "")).startswith("chunk-")
    ]
    has_overview = any(str(p.get("article_number")) == "overview" for p in payloads)
    en_articles = sum(1 for p in articles if has_statutory_english(p))
    total_articles = len(articles)

    if total_articles == 0:
        tier = "summary_only" if has_overview else "not_applicable"
    elif en_articles == total_articles:
        tier = "official"
    elif en_articles > 0:
        tier = "partial"
    elif has_overview:
        tier = "summary_only"
    else:
        tier = "machine"

    ratio = round(en_articles / total_articles, 2) if total_articles else 0.0
    disclaimer = _DISCLAIMERS.get(tier, {}).get(user_lang)

    return {
        "tier": tier,
        "statutory_en_ratio": ratio if total_articles else None,
        "chunks_retrieved": len(payloads),
        "disclaimer": disclaimer,
    }
