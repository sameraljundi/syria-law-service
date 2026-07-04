# -*- coding: utf-8 -*-
"""
guardrails.py — Output validation and envelope builders.
"""
from __future__ import annotations

import json
import logging
import os

from orchestrator.schemas import (
    Intent,
    Persona,
    LegalAnswer,
    InvestmentAnswer,
    InvestmentRiskLevel,
    OpportunitySize,
    OpportunitySector,
)

logger = logging.getLogger(__name__)


class PostgresCorpus:
    def __init__(self, db_url=None):
        self._db_url = db_url
        self._known_ids = set()
        self._loaded = False

    def _load(self):
        if self._loaded:
            return
        try:
            import psycopg2

            url = self._db_url or os.environ.get("POSTGRES_URL", "")
            if not url:
                logger.warning("PostgresCorpus: POSTGRES_URL not set")
                self._loaded = True
                return
            conn = psycopg2.connect(url)
            cur = conn.cursor()
            cur.execute("SELECT id FROM laws;")
            self._known_ids = {row[0] for row in cur.fetchall()}
            cur.close()
            conn.close()
        except Exception as e:
            logger.warning("PostgresCorpus: failed: %s", e)
        self._loaded = True

    def law_exists(self, law_id):
        self._load()
        return True if not self._known_ids else law_id in self._known_ids


class MockCorpus:
    def law_exists(self, law_id):
        return True


class GuardrailViolation(Exception):
    def __init__(self, violations):
        self.violations = violations
        super().__init__("; ".join(violations))


_RISK_MAP = {
    "low": InvestmentRiskLevel.LOW,
    "low_risk": InvestmentRiskLevel.LOW,
    "low risk": InvestmentRiskLevel.LOW,
    "minor": InvestmentRiskLevel.LOW,
    "medium": InvestmentRiskLevel.MEDIUM,
    "med": InvestmentRiskLevel.MEDIUM,
    "moderate": InvestmentRiskLevel.MEDIUM,
    "medium_risk": InvestmentRiskLevel.MEDIUM,
    "medium risk": InvestmentRiskLevel.MEDIUM,
    "mid": InvestmentRiskLevel.MEDIUM,
    "elevated": InvestmentRiskLevel.HIGH,
    "high": InvestmentRiskLevel.HIGH,
    "high_risk": InvestmentRiskLevel.HIGH,
    "high risk": InvestmentRiskLevel.HIGH,
    "very_high": InvestmentRiskLevel.VERY_HIGH,
    "very high": InvestmentRiskLevel.VERY_HIGH,
    "veryhigh": InvestmentRiskLevel.VERY_HIGH,
    "very_high_risk": InvestmentRiskLevel.VERY_HIGH,
    "very high risk": InvestmentRiskLevel.VERY_HIGH,
    "critical": InvestmentRiskLevel.VERY_HIGH,
    "severe": InvestmentRiskLevel.VERY_HIGH,
    "extreme": InvestmentRiskLevel.VERY_HIGH,
}


def _coerce_risk(raw):
    if isinstance(raw, InvestmentRiskLevel):
        return raw if raw != InvestmentRiskLevel.UNKNOWN else InvestmentRiskLevel.MEDIUM
    try:
        r = InvestmentRiskLevel(raw)
        return r if r != InvestmentRiskLevel.UNKNOWN else InvestmentRiskLevel.MEDIUM
    except Exception:
        n = str(raw).lower().strip().replace("-", "_").replace(" ", "_") if raw else ""
        return _RISK_MAP.get(n, InvestmentRiskLevel.MEDIUM)


def _normalize_risk_in_dict(d):
    if "risk_level" in d:
        d["risk_level"] = _coerce_risk(d["risk_level"]).value
    if "global_risk_level" in d:
        d["global_risk_level"] = _coerce_risk(d["global_risk_level"]).value
    for s in d.get("sections", []):
        if isinstance(s, dict):
            _normalize_risk_in_dict(s)
    if isinstance(d.get("corrected_output"), dict):
        _normalize_risk_in_dict(d["corrected_output"])
    if isinstance(d.get("result"), dict):
        _normalize_risk_in_dict(d["result"])
    return d


def _coerce_str(val, default=None):
    if val is None:
        return default
    return str(val)


def _extract_law_refs(raw_refs):
    result = []
    if not isinstance(raw_refs, list):
        return result
    for r in raw_refs:
        if isinstance(r, dict):
            result.append({
                "law_id": _coerce_str(r.get("law_id"), ""),
                "law_number": _coerce_str(r.get("law_number"), ""),
                "article": _coerce_str(r.get("article")),
                "status": _coerce_str(r.get("status")),
                "issuer_type": _coerce_str(r.get("issuer_type")),
            })
        elif isinstance(r, (str, int, float)):
            s = str(r).strip()
            if s:
                result.append({"law_id": s, "law_number": s})
        elif hasattr(r, "law_id"):
            result.append({
                "law_id": _coerce_str(getattr(r, "law_id"), ""),
                "law_number": _coerce_str(getattr(r, "law_number", ""), ""),
                "article": _coerce_str(getattr(r, "article", None)),
                "status": _coerce_str(getattr(r, "status", None)),
                "issuer_type": _coerce_str(getattr(r, "issuer_type", None)),
            })
    return result


def _safe_body(value) -> str:
    """Coerce any value to a clean string body; never returns a raw dict repr."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("text", "body", "answer_ar", "answer_en", "summary", "content"):
            if isinstance(value.get(key), str) and value[key].strip():
                return value[key]
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        parts = [_safe_body(item) for item in value]
        return "\n".join(p for p in parts if p)
    return str(value)


def _ensure_legal_refs(raw, sections, intermediate_results):
    collected = []
    if isinstance(raw.get("law_refs"), list):
        collected.extend(_extract_law_refs(raw.get("law_refs", [])))
    if isinstance(raw.get("law_refs_display"), list):
        collected.extend(_extract_law_refs(raw.get("law_refs_display", [])))
    if isinstance(raw.get("global_law_refs"), list):
        collected.extend(_extract_law_refs(raw.get("global_law_refs", [])))
    for s in sections:
        collected.extend(s.get("law_refs", []))
    if not collected and isinstance(intermediate_results, list):
        for step in reversed(intermediate_results):
            for key in ("agent_result", "result", "corrected_output"):
                candidate = step.get(key, {})
                if isinstance(candidate, dict):
                    collected.extend(_extract_law_refs(candidate.get("law_refs", [])))
                    collected.extend(_extract_law_refs(candidate.get("global_law_refs", [])))
                    if candidate.get("law_refs_display"):
                        collected.extend(_extract_law_refs(candidate.get("law_refs_display", [])))
            if collected:
                break

    seen, deduped = set(), []
    for r in collected:
        key = r.get("law_id") or (r.get("law_number"), r.get("article"))
        if key and key not in seen:
            seen.add(key)
            deduped.append(r)
    return deduped


def _build_legal_envelope(intent, persona, query, raw, intermediate_results=None):
    fa = raw.get("formatted_answer", raw)
    sections = []

    language_mode = "bilingual"
    if isinstance(intermediate_results, list) and intermediate_results:
        language_mode = intermediate_results[0].get("language_mode", "bilingual")

    if isinstance(fa.get("sections"), list):
        for s in fa["sections"]:
            sections.append({
                "title": _safe_body(s.get("title", "")),
                "body": _safe_body(s.get("body", "")),
                "law_refs": _extract_law_refs(s.get("law_refs", [])),
            })
    elif isinstance(fa.get("answer_ar"), str) or isinstance(fa.get("answer_en"), str):
        body_ar = fa.get("answer_ar", "")
        body_en = fa.get("answer_en", "")
        body = (body_ar + "\n\n" + body_en).strip() if body_ar and body_en else body_ar or body_en
        sections.append({
            "title": _safe_body(fa.get("title", "Response")),
            "body": _safe_body(body),
            "law_refs": _extract_law_refs(fa.get("law_refs", [])),
        })
    elif fa.get("body") is not None:
        sections.append({
            "title": _safe_body(fa.get("title", "Summary")),
            "body": _safe_body(fa["body"]),
            "law_refs": _extract_law_refs(fa.get("law_refs", [])),
        })
    else:
        fallback_body = _safe_body(
            fa.get("body") or fa.get("summary") or fa.get("answer_ar") or fa.get("answer_en") or fa
        )
        sections.append({
            "title": _safe_body(fa.get("title", "Response")),
            "body": fallback_body,
            "law_refs": [],
        })

    global_refs = _ensure_legal_refs(fa, sections, intermediate_results)
    if not global_refs:
        global_refs = []

    disclaimer = "This information is for general reference only and does not constitute legal advice."
    if language_mode == "ar":
        disclaimer = "هذه المعلومات لأغراض مرجعية عامة فقط ولا تشكل مشورة قانونية."
    elif language_mode in ("bilingual", "investor_ar_en"):
        disclaimer = "هذه المعلومات لأغراض مرجعية عامة فقط ولا تشكل مشورة قانونية. / This information is for general reference only and does not constitute legal advice."

    return {
        "intent": intent,
        "persona": persona,
        "query": query,
        "sections": sections,
        "global_law_refs": global_refs,
        "is_legal_advice": bool(fa.get("is_legal_advice", False)),
        "disclaimer": fa.get("disclaimer", disclaimer),
        "warnings": fa.get("warnings", []),
    }


def _build_investment_envelope(intent, persona, query, raw, intermediate_results=None):
    inner = raw
    if "corrected_output" in raw:
        co = raw["corrected_output"]
        inner = co.get("result", co) if isinstance(co, dict) else raw
    if "formatted_answer" in inner:
        inner = inner["formatted_answer"]

    language_mode = "bilingual"
    if isinstance(intermediate_results, list) and intermediate_results:
        language_mode = intermediate_results[0].get("language_mode", "bilingual")

    sections = []
    raw_sections = inner.get("sections", [])
    answer_en = _safe_body(inner.get("answer_en") or "")
    answer_ar = _safe_body(inner.get("answer_ar") or "")
    has_formatted = bool(answer_en or answer_ar)
    envelope_refs = _extract_law_refs(
        (inner.get("law_refs_display") or []) + (inner.get("global_law_refs") or [])
    )

    if not raw_sections and not has_formatted and intermediate_results:
        for step in reversed(intermediate_results):
            res = step.get("agent_result", {})
            if isinstance(res, dict):
                if "corrected_output" in res and isinstance(res["corrected_output"], dict):
                    res = res["corrected_output"]
                if res.get("sections") or res.get("answer_en") or res.get("answer_ar"):
                    raw_sections = res.get("sections") or []
                    if not answer_en:
                        answer_en = _safe_body(res.get("answer_en") or "")
                    if not answer_ar:
                        answer_ar = _safe_body(res.get("answer_ar") or "")
                    has_formatted = bool(answer_en or answer_ar)
                    if not envelope_refs:
                        envelope_refs = _extract_law_refs(
                            (res.get("law_refs_display") or []) + (res.get("global_law_refs") or [])
                        )
                    break

    for s in raw_sections:
        if not isinstance(s, dict):
            continue
        opps = []
        for o in s.get("opportunities", []):
            if isinstance(o, str):
                opps.append({
                    "id": f"opp-{abs(hash(o)) % 100000}",
                    "title": o,
                    "summary": o,
                    "sector": OpportunitySector.OTHER,
                    "size": OpportunitySize.SMALL,
                })
            elif isinstance(o, dict):
                opps.append({
                    "id": _coerce_str(o.get("id"), f"opp-{abs(hash(o.get('title', ''))) % 100000}"),
                    "title": _coerce_str(o.get("title"), ""),
                    "summary": _coerce_str(o.get("summary") or o.get("description", ""), ""),
                    "sector": o.get("sector", OpportunitySector.OTHER),
                    "size": o.get("size", OpportunitySize.SMALL),
                    "location": _coerce_str(o.get("location")),
                    "last_updated": _coerce_str(o.get("last_updated")),
                    "regulatory_note": _coerce_str(o.get("regulatory_note")),
                    "linked_law_refs": _extract_law_refs(o.get("linked_law_refs", [])),
                })
        body = _safe_body(s.get("body", ""))
        refs = _extract_law_refs(s.get("law_refs", [])) or list(envelope_refs)
        if body or opps:
            sections.append({
                "title": _safe_body(s.get("title", "")),
                "body": body,
                "opportunities": opps,
                "law_refs": refs,
                "risk_level": _coerce_risk(s.get("risk_level") or inner.get("global_risk_level") or "medium"),
            })

    # Ready-envelope path: prefer answer_en/answer_ar when section bodies are empty/weak.
    has_section_body = any((s.get("body") or "").strip() for s in sections)
    if has_formatted and not has_section_body:
        is_arabic = (language_mode == "ar") or any("\u0600" <= c <= "\u06ff" for c in query)
        if language_mode == "ar":
            body = answer_ar or answer_en
        elif language_mode == "en":
            body = answer_en or answer_ar
        else:
            body = "\n\n".join(p for p in (answer_en, answer_ar) if p).strip() or answer_en or answer_ar
        sections = [{
            "title": "الاستجابة" if is_arabic else "Response",
            "body": body,
            "opportunities": [],
            "law_refs": list(envelope_refs),
            "risk_level": _coerce_risk(inner.get("global_risk_level") or "medium"),
        }]

    if not sections:
        is_arabic = (language_mode == "ar") or any("\u0600" <= c <= "\u06ff" for c in query)
        if language_mode == "ar":
            body = answer_ar or inner.get("body") or inner.get("summary") or ""
        elif language_mode == "en":
            body = answer_en or inner.get("body") or inner.get("summary") or ""
        else:
            body = answer_en or answer_ar or inner.get("body") or inner.get("summary") or ""

        body = _safe_body(body)
        sections = [{
            "title": "الاستجابة" if is_arabic else "Response",
            "body": body,
            "opportunities": [],
            "law_refs": list(envelope_refs),
            "risk_level": _coerce_risk(inner.get("global_risk_level") or "medium"),
        }]

    raw_disclaimers = inner.get("disclaimers")
    if not raw_disclaimers and intermediate_results:
        for step in reversed(intermediate_results):
            res = step.get("agent_result", {})
            if isinstance(res, dict):
                if "corrected_output" in res and isinstance(res["corrected_output"], dict):
                    res = res["corrected_output"]
                if res.get("disclaimers"):
                    raw_disclaimers = res["disclaimers"]
                    break

    if isinstance(raw_disclaimers, list):
        disclaimers = [str(d) for d in raw_disclaimers if d is not None]
    else:
        if language_mode == "ar":
            disclaimers = [
                "هذه المعلومات لأغراض مرجعية عامة فقط ولا تشكل مشورة استثمارية."
            ]
        elif language_mode in ("bilingual", "investor_ar_en"):
            disclaimers = [
                "هذه المعلومات لأغراض مرجعية عامة فقط ولا تشكل مشورة استثمارية.",
                "This is general information only and does not constitute investment advice.",
            ]
        else:
            disclaimers = [
                "This is general information only and does not constitute investment advice."
            ]

    global_risk = inner.get("global_risk_level") or inner.get("risk_level")
    if not global_risk and intermediate_results:
        for step in reversed(intermediate_results):
            res = step.get("agent_result", {})
            if isinstance(res, dict):
                if "corrected_output" in res and isinstance(res["corrected_output"], dict):
                    res = res["corrected_output"]
                global_risk = res.get("global_risk_level") or res.get("risk_level")
                if global_risk:
                    break

    return {
        "intent": intent,
        "persona": persona,
        "query": query,
        "sections": sections,
        "global_law_refs": _ensure_legal_refs(inner, sections, intermediate_results),
        "global_risk_level": _coerce_risk(global_risk),
        "disclaimers": disclaimers,
    }


def enforce_legal_invariants(answer, corpus):
    violations = []
    if answer.is_legal_advice:
        violations.append("is_legal_advice must be False")
    if answer.intent not in (Intent.FAQ, Intent.TAX_QUERY):
        has_refs = bool(answer.global_law_refs) or any(section.law_refs for section in answer.sections)
        if not has_refs:
            violations.append("law_refs: legal answers must contain at least one law reference")
    if violations:
        raise GuardrailViolation(violations)
    return answer


def enforce_investment_invariants(answer, corpus):
    violations = []
    if not answer.disclaimers:
        violations.append("disclaimers: investment answers must include at least one disclaimer")
    if answer.global_risk_level == InvestmentRiskLevel.UNKNOWN:
        violations.append("risk_level: global risk level cannot be unknown")
    for section in answer.sections:
        if section.risk_level == InvestmentRiskLevel.UNKNOWN:
            violations.append("risk_level: section risk level cannot be unknown")
        for opp in section.opportunities:
            if opp.size in (OpportunitySize.MEGA, OpportunitySize.SOVEREIGN):
                if section.risk_level in (InvestmentRiskLevel.LOW, InvestmentRiskLevel.UNKNOWN):
                    violations.append(
                        f"MEGA/SOVEREIGN opportunity cannot have risk_level={section.risk_level}"
                    )
    if violations:
        raise GuardrailViolation(violations)
    return answer


def compute_confidence(final_output: dict, intermediate_results=None, violations: list | None = None) -> str:
    """Heuristic confidence: high | medium | low (no extra LLM)."""
    hits = []
    for step in intermediate_results or []:
        if not isinstance(step, dict):
            continue
        tr = step.get("tool_result") or {}
        if tr.get("tool") == "rag_search":
            hits.extend(tr.get("hits") or [])

    scores = [float(h.get("score", 0)) for h in hits if isinstance(h, dict) and "error" not in h]
    avg_top3 = sum(sorted(scores, reverse=True)[:3]) / max(min(len(scores), 3), 1) if scores else 0.0

    refs = final_output.get("global_law_refs") or final_output.get("law_refs_display") or []
    refs_count = len(refs) if isinstance(refs, list) else 0
    violation_count = len(violations or [])
    sections = final_output.get("sections") or []
    section_count = len(sections) if isinstance(sections, list) else 0
    unsupported_claim_ratio = (
        violation_count / max(section_count, 1) if violation_count else 0.0
    )

    if avg_top3 >= 0.65 and refs_count >= 1 and violation_count == 0 and unsupported_claim_ratio < 0.5:
        return "high"
    if unsupported_claim_ratio >= 1.0 and refs_count == 0:
        return "low"
    if avg_top3 >= 0.45 or refs_count >= 1:
        return "medium"
    return "low"


def build_low_confidence_envelope(lang: str = "en") -> dict:
    body_en = (
        "I could not find sufficient authoritative sources to answer this question confidently. "
        "Please refine your query with a specific law number, article, or legal topic."
    )
    body_ar = (
        "لم أتمكن من العثور على مصادر موثوقة كافية للإجابة على هذا السؤال بثقة. "
        "يرجى توضيح السؤال بذكر رقم قانون أو مادة أو موضوع قانوني محدد."
    )
    body = body_ar if lang == "ar" else body_en
    return {
        "sections": [{"title": "Response", "body": body, "law_refs": []}],
        "global_law_refs": [],
        "warnings": ["insufficient_sources"],
        "confidence": "low",
    }


def patch_missing_law_refs(final_output: dict, intermediate_results=None) -> dict:
    """Inject law_refs from retrieval steps when synthesis omitted them."""
    if not isinstance(final_output, dict):
        return final_output

    sections_in = final_output.get("sections", [])
    if not isinstance(sections_in, list):
        sections_in = []

    refs = _ensure_legal_refs(final_output, sections_in, intermediate_results)
    if not refs:
        return final_output

    import copy
    out = copy.deepcopy(final_output)
    out["global_law_refs"] = refs
    out["law_refs_display"] = refs

    sections = out.get("sections")
    if isinstance(sections, list):
        for section in sections:
            if isinstance(section, dict) and not section.get("law_refs"):
                section["law_refs"] = refs[:3]
    return out


def validate_final_output(intent, final_output, intermediate_results, corpus=None):
    if corpus is None:
        corpus = MockCorpus()
    if isinstance(intermediate_results, list):
        init = intermediate_results[0] if intermediate_results else {}
        query = init.get("query", "")
        persona = init.get("persona", Persona.GENERAL)
    else:
        query = intermediate_results.get("query", "")
        persona = intermediate_results.get("persona", Persona.GENERAL)

    is_investment = intent in (
        Intent.INVESTMENT_QUERY,
        Intent.COMPLIANCE_CHECK,
        Intent.OPPORTUNITY_ASSESSMENT,
    )

    if is_investment:
        _normalize_risk_in_dict(final_output)
        envelope = _build_investment_envelope(intent, persona, query, final_output, intermediate_results)
        answer = InvestmentAnswer(**envelope)
        dumped = enforce_investment_invariants(answer, corpus).model_dump()
        # Surface ready-envelope fields for clients that read answer_en / law_refs_display.
        bodies = [
            str(s.get("body") or "")
            for s in (dumped.get("sections") or [])
            if isinstance(s, dict) and s.get("body")
        ]
        dumped["answer_en"] = (
            (final_output or {}).get("answer_en")
            or ("\n\n".join(bodies) if bodies else "")
        )
        dumped["answer_ar"] = (final_output or {}).get("answer_ar") or ""
        dumped["law_refs_display"] = (
            dumped.get("global_law_refs")
            or (final_output or {}).get("law_refs_display")
            or []
        )
        return dumped

    envelope = _build_legal_envelope(intent, persona, query, final_output, intermediate_results)
    answer = LegalAnswer(**envelope)
    dumped = enforce_legal_invariants(answer, corpus).model_dump()
    if isinstance(final_output, dict) and final_output.get("ready_envelope"):
        dumped.setdefault("answer_en", final_output.get("answer_en") or "")
        dumped.setdefault("answer_ar", final_output.get("answer_ar") or "")
        dumped.setdefault(
            "law_refs_display",
            dumped.get("global_law_refs") or final_output.get("law_refs_display") or [],
        )
    return dumped
