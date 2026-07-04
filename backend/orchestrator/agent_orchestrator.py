# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
import os
import hashlib
from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from orchestrator.schemas import OrchestratorRequest, OrchestratorResponse, Intent
from orchestrator.intent_router import route_intent
from orchestrator.planner import build_plan, select_plan_profile, _detect_domain
from orchestrator.executor import execute_plan, _agent_dispatch
from orchestrator.guardrails import (
    validate_final_output,
    GuardrailViolation,
    MockCorpus,
    PostgresCorpus,
    patch_missing_law_refs,
    compute_confidence,
    build_low_confidence_envelope,
)
from orchestrator.memory_store import (
    format_memory_block,
    retrieve_memories,
    write_interaction_async,
)
from orchestrator.tracing import QueryTrace, new_correlation_id
from orchestrator.refinement_loop import run_refinement_loop, refine_query_with_profile
from orchestrator.cache import (
    get_retrieval_cache,
    set_retrieval_cache,
    get_faq_synthesis,
    set_faq_synthesis,
    get_envelope_cache,
    set_envelope_cache,
)
from orchestrator.llm_client import (
    complete_text,
    is_out_of_scope,
    is_summary_query,
    is_short_query,
)
from tools.rag_search import search_with_stats, access_tiers_from_metadata
from tools.hybrid_retrieval import classify_retrieval_profile
from tools.collection_router import COLLECTION_GUIDES, route_query

_RISK_ALIASES: Dict[str, str] = {
    "low": "low",
    "l": "low",
    "minor": "low",
    "medium": "medium",
    "med": "medium",
    "moderate": "medium",
    "mid": "medium",
    "high": "high",
    "h": "high",
    "very_high": "very_high",
    "very high": "very_high",
    "veryhigh": "very_high",
    "critical": "very_high",
    "extreme": "very_high",
    "severe": "very_high",
}


def _normalise_risk(output: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(output, dict):
        return output

    if "risk_level" in output:
        raw = str(output["risk_level"]).lower().strip().replace(" ", "_")
        output["risk_level"] = _RISK_ALIASES.get(raw, "medium")

    if "global_risk_level" in output:
        raw = str(output["global_risk_level"]).lower().strip().replace(" ", "_")
        output["global_risk_level"] = _RISK_ALIASES.get(raw, "medium")

    for section in output.get("sections", []):
        if isinstance(section, dict):
            _normalise_risk(section)

    corrected = output.get("corrected_output")
    if isinstance(corrected, dict):
        _normalise_risk(corrected)

    result = output.get("result")
    if isinstance(result, dict):
        _normalise_risk(result)

    return output


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

_ENV = os.getenv("ENV", "development").lower()
_corpus = MockCorpus() if _ENV == "test" else PostgresCorpus()

MAX_CORRECTION_ROUNDS = int(
    os.getenv(
        "CITATION_GUARD_MAX_ROUNDS",
        "1" if _ENV in ("development", "test") else "2",
    )
)
MAX_REFINE_ROUNDS = int(os.getenv("MAX_REFINE_ROUNDS", "1"))
CONFIDENCE_REFUSE_THRESHOLD = os.getenv("CONFIDENCE_REFUSE_THRESHOLD", "low")


class EmbedUnavailableError(RuntimeError):
    """Raised when Ollama embedding endpoint is unreachable."""


def _max_refine_rounds(intent: Intent) -> int:
    if intent == Intent.LEGAL_ANALYSIS:
        return int(os.getenv("MAX_REFINE_ROUNDS_LEGAL_ANALYSIS", "3"))
    return MAX_REFINE_ROUNDS


def _static_faq_hit(query: str) -> Optional[List[Dict]]:
    path = os.getenv("STATIC_FAQ_JSON", "data/static_faq.json")
    try:
        import json
        from pathlib import Path
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        qnorm = query.strip().lower()
        for row in data.get("faqs", []):
            if not isinstance(row, dict):
                continue
            for key in ("query_en", "query_ar", "query"):
                if str(row.get(key, "")).strip().lower() == qnorm:
                    return [{
                        "score": 1.0,
                        "payload": {
                            "document_id": row.get("id", "STATIC_FAQ"),
                            "text_english": row.get("answer_en", row.get("answer", "")),
                            "text_arabic": row.get("answer_ar", ""),
                            "title_en": row.get("title", "FAQ"),
                        },
                        "collection": "static_faq",
                    }]
    except Exception as e:
        logger.debug("static FAQ lookup skipped: %s", e)
    return None


def _citation_guard_correct(
    intent: Intent,
    output: Dict[str, Any],
    violations: List[str],
    intermediate: List[Dict[str, Any]],
    round_num: int,
) -> Dict[str, Any]:
    correction_payload = {
        "intent": intent.value if hasattr(intent, "value") else str(intent),
        "original_output": output,
        "guardrail_violations": violations,
        "instruction": (
            "The output above failed guardrail validation. "
            "Return ONLY valid JSON matching the same schema. "
            "Do not include markdown, explanation, or code fences. "
            "Fix ONLY the issues listed in guardrail_violations. "
            f"Correction round {round_num} of {MAX_CORRECTION_ROUNDS}."
        ),
    }

    corrected = _agent_dispatch(
        agent_name="CitationGuardAgent",
        step_payload=correction_payload,
        context=intermediate,
    )

    if not isinstance(corrected, dict):
        return output

    candidate = corrected.get("corrected_output", corrected)
    if not isinstance(candidate, dict):
        return output

    return candidate


def _build_safe_output(body: str) -> Dict[str, Any]:
    return {
        "sections": [{"title": "Response", "body": body, "law_refs": []}],
        "global_law_refs": [],
        "warnings": [],
    }


def _summary_body(req: OrchestratorRequest) -> str:
    history_text = ""
    user_id = req.user_id or req.session_id or ""
    try:
        memories = retrieve_memories(user_id=user_id, query=req.query, k=10) if user_id else []
        if memories:
            history_text = format_memory_block(memories)
    except Exception as e:
        logger.warning("Summary: memory fetch failed: %s", e)

    lang = getattr(req, "lang", "en")
    if not history_text:
        return (
            "لا يوجد سجل محادثة في هذه الجلسة."
            if lang == "ar"
            else "No conversation history found for this session."
        )

    try:
        return complete_text(
            prompt=f"Summarize this conversation history concisely:\n\n{history_text}",
            system="You are a helpful assistant. Summarize clearly in the same language as the history.",
            fast=True,
        )
    except Exception as e:
        logger.warning("Summary: LLM summarization failed: %s", e)
        return history_text[:800]


def _retrieval_pre_pass(req: OrchestratorRequest, intent: Intent) -> List[Dict]:
    domain = _detect_domain(req.query)
    intent_val = intent.value if hasattr(intent, "value") else str(intent)
    cached = get_retrieval_cache(req.query, intent_val, domain)
    if cached is not None:
        logger.info("retrieval cache hit query=%.40s", req.query)
        return cached

    tiers = access_tiers_from_metadata(req.metadata or {})
    force = [COLLECTION_GUIDES] if route_query(req.query) == [COLLECTION_GUIDES] else None
    embed_error: Optional[Exception] = None
    try:
        hits, stats = search_with_stats(
            query=req.query,
            domain=domain,
            force_collections=force,
            access_tiers=tiers,
        )
        if hits and not (len(hits) == 1 and hits[0].get("error")):
            if req.metadata is None:
                req.metadata = {}
            req.metadata["hybrid_stats"] = stats
            req.metadata["retrieval_profile"] = classify_retrieval_profile(
                stats.get("dense_count", 0),
                stats.get("sparse_count", 0),
            )
            set_retrieval_cache(req.query, intent_val, domain, hits)
            return hits
    except Exception as e:
        embed_error = e
        logger.warning("retrieval pre-pass failed: %s", e)

    # Degraded mode: Postgres catalog fallback when Qdrant/embed unavailable
    pg_hits: List[Dict] = []
    try:
        from tools.pg_law_lookup import search_laws
        laws = search_laws(query=req.query, scope=[domain] if domain else None)
        if laws:
            logger.info("degraded PG fallback: %d law(s)", len(laws))
            pg_hits = [
                {
                    "score": 0.5,
                    "payload": {
                        "document_id": l.get("id") or l.get("law_id"),
                        "title_en": l.get("title_en"),
                        "title_ar": l.get("title_ar"),
                        "text_english": l.get("summary_en") or "",
                        "status": l.get("status", "active"),
                    },
                    "collection": "postgres_catalog",
                }
                for l in laws[:5]
                if isinstance(l, dict)
            ]
    except Exception as e:
        logger.warning("PG degraded fallback failed: %s", e)

    if pg_hits:
        return pg_hits

    faq = _static_faq_hit(req.query)
    if faq:
        logger.info("static FAQ fallback hit")
        return faq

    if embed_error is not None:
        raise EmbedUnavailableError(str(embed_error)) from embed_error
    return []


def _should_skip_citation_guard(plan_profile: str, intermediate: List[Dict], output: Dict) -> bool:
    # Ready advisory envelopes already include answer + refs; skip CitationGuard LLM.
    if isinstance(output, dict) and output.get("ready_envelope") and (
        output.get("answer_en") or output.get("answer_ar") or output.get("sections")
    ):
        return True
    if plan_profile != "light":
        return False
    refs = output.get("law_refs_display") or output.get("global_law_refs") or []
    if not refs:
        return False
    try:
        validate_final_output(
            intent=Intent.LAW_LOOKUP,
            final_output=output,
            intermediate_results=intermediate,
            corpus=_corpus,
        )
        return True
    except (GuardrailViolation, ValidationError):
        return False


def _refine_query(original: str, intermediate: List[Dict]) -> str:
    hits = []
    for step in intermediate:
        tr = (step or {}).get("tool_result") or {}
        if tr.get("tool") == "rag_search":
            hits.extend(tr.get("hits") or [])
    titles = []
    for h in hits[:3]:
        pl = (h or {}).get("payload") or {}
        t = pl.get("title_en") or pl.get("title_ar") or pl.get("document_id")
        if t:
            titles.append(str(t))
    if titles:
        return f"{original} — focus on: {', '.join(titles[:2])}"
    return f"{original} Syrian law statute article"


def handle_query(req: OrchestratorRequest) -> OrchestratorResponse:
    correlation_id = (req.metadata or {}).get("correlation_id") or new_correlation_id()
    if req.metadata is None:
        req.metadata = {}
    req.metadata["correlation_id"] = correlation_id
    try:
        from tools.tenant_access import apply_tenant_metadata
        req.metadata = apply_tenant_metadata(req.metadata)
    except Exception:
        pass
    trace = QueryTrace(correlation_id=correlation_id)

    intent = route_intent(req)
    lang = getattr(req, "lang", "en") or "en"

    if is_out_of_scope(req.query):
        body_en = "This topic is outside the scope of Syrian legal sources."
        body_ar = "هذا الموضوع خارج نطاق المصادر القانونية السورية."
        return OrchestratorResponse(
            intent=intent,
            persona=req.persona,
            raw_output={
                "answer_en": body_en,
                "answer_ar": body_ar,
                "primary_language": "ar",
            },
            safe_output=_build_safe_output(body_ar if lang == "ar" else body_en),
            steps=[],
            warnings=["out_of_scope"],
            intermediate=[],
            correlation_id=correlation_id,
            timing_summary=trace.summary(),
        )

    if is_short_query(req.query):
        body_ar = "يرجى تقديم سؤال أكثر تفصيلاً للحصول على إجابة دقيقة."
        body_en = "Please provide a more detailed question."
        return OrchestratorResponse(
            intent=Intent.FAQ,
            persona=req.persona,
            raw_output={
                "answer_ar": body_ar,
                "answer_en": body_en,
                "primary_language": "ar",
            },
            safe_output=_build_safe_output(body_ar),
            steps=[],
            warnings=[],
            intermediate=[],
            correlation_id=correlation_id,
            timing_summary=trace.summary(),
        )

    if is_summary_query(req.query):
        body = _summary_body(req)
        return OrchestratorResponse(
            intent=Intent.FAQ,
            persona=req.persona,
            raw_output={"answer_en": body, "answer_ar": body},
            safe_output=_build_safe_output(body),
            steps=[],
            warnings=[],
            intermediate=[],
            correlation_id=correlation_id,
            timing_summary=trace.summary(),
        )

    cached_faq = get_faq_synthesis(req.query)
    if cached_faq:
        logger.info("FAQ synthesis cache hit")
        return OrchestratorResponse(
            intent=intent,
            persona=req.persona,
            raw_output=cached_faq,
            safe_output=cached_faq if "sections" in cached_faq else _build_safe_output(str(cached_faq)),
            steps=[],
            warnings=[],
            intermediate=[],
            correlation_id=correlation_id,
            timing_summary=trace.summary(),
            plan_profile="light",
            confidence="high",
        )

    retrieval_hits = _retrieval_pre_pass(req, intent)
    plan_profile = select_plan_profile(intent, req.query, retrieval_hits)

    # Semantic envelope cache: query + lang + doc/law fingerprint
    _doc_ids = []
    _law_ids = []
    for h in retrieval_hits or []:
        pl = (h or {}).get("payload") or {}
        did = pl.get("document_id") or pl.get("doc_id")
        if did:
            _doc_ids.append(str(did))
        lid = pl.get("law_id") or pl.get("law_number")
        if lid:
            _law_ids.append(str(lid))
    _domain = _detect_domain(req.query) if callable(_detect_domain) else None
    try:
        from tools.domain_config import detect_domain as _dd
        _domain = _dd(req.query)
    except Exception:
        pass
    cached_env = get_envelope_cache(
        req.query,
        lang=lang,
        document_ids=_doc_ids,
        law_ids=_law_ids,
        domain=_domain,
        plan_profile=plan_profile,
    )
    if cached_env:
        logger.info("envelope cache hit")
        return OrchestratorResponse(
            intent=intent,
            persona=req.persona,
            raw_output=cached_env,
            safe_output=cached_env if "sections" in cached_env or cached_env.get("ready_envelope") else _build_safe_output(str(cached_env)),
            steps=[],
            warnings=["envelope_cache_hit"],
            intermediate=[],
            correlation_id=correlation_id,
            timing_summary=trace.summary(),
            plan_profile=plan_profile,
            confidence="high",
        )

    plan = build_plan(intent=intent, req=req, retrieval_hits=retrieval_hits, plan_profile=plan_profile)
    plan.correlation_id = correlation_id

    if req.user_id:
        memories = retrieve_memories(user_id=req.user_id, query=req.query)
        plan.user_id = req.user_id
        plan.memories = memories
        plan.memory_context = format_memory_block(memories)
        if memories:
            logger.info("Loaded %d user memory item(s) for user=%s", len(memories), req.user_id)

    if req.session_id:
        from orchestrator.db import get_recent_thread_context

        conv = get_recent_thread_context(req.session_id)
        if conv:
            plan.conversation_context = conv
            logger.info("Loaded conversation context for session=%s", req.session_id)

    logger.info(
        "Query correlation_id=%s intent=%s persona=%s profile=%s steps=%d",
        correlation_id,
        intent,
        req.persona.value if hasattr(req.persona, "value") else req.persona,
        plan.plan_profile,
        len(plan.steps),
    )

    intermediate, final_output = execute_plan(plan, trace=trace)
    final_output = _normalise_risk(final_output)

    intermediate, final_output, plan, refinement_records = run_refinement_loop(
        req,
        intent,
        plan,
        trace,
        intermediate,
        final_output,
        refine_query_fn=refine_query_with_profile,
        normalise_fn=_normalise_risk,
        execute_plan_fn=execute_plan,
        corpus=_corpus,
    )

    plateau_warnings: List[str] = []
    for rec in refinement_records:
        if rec.get("stop_reason") == "no_new_hits":
            plateau_warnings.append("corpus_may_lack_specific_guidance")

    confidence = compute_confidence(final_output, intermediate)
    if confidence == CONFIDENCE_REFUSE_THRESHOLD:
        try:
            from orchestrator.db import insert_query_miss
            insert_query_miss(
                user_id=req.user_id,
                session_id=req.session_id,
                correlation_id=correlation_id,
                query_hash=hashlib.sha256(req.query.encode()).hexdigest(),
                confidence=confidence,
            )
        except Exception as e:
            logger.warning("query_miss log failed: %s", e)
        low_env = build_low_confidence_envelope(lang=lang)
        low_warnings = list(dict.fromkeys(low_env.get("warnings", []) + plateau_warnings))
        return OrchestratorResponse(
            intent=intent,
            persona=req.persona,
            raw_output=final_output,
            safe_output=low_env,
            steps=plan.steps,
            warnings=low_warnings,
            intermediate=intermediate,
            correlation_id=correlation_id,
            timing_summary=trace.summary(),
            plan_profile=plan.plan_profile,
            confidence="low",
            retrieval_profile=(req.metadata or {}).get("retrieval_profile"),
            hybrid_stats=(req.metadata or {}).get("hybrid_stats"),
        )

    current_output = final_output
    warnings: List[str] = []
    safe_output: Dict[str, Any] = {}
    skip_citation = _should_skip_citation_guard(plan.plan_profile, intermediate, current_output)

    for round_num in range(1, MAX_CORRECTION_ROUNDS + 2):
        try:
            safe_output = validate_final_output(
                intent=intent,
                final_output=current_output,
                intermediate_results=intermediate,
                corpus=_corpus,
            )
            warnings = []
            break

        except GuardrailViolation as gv:
            logger.warning("GuardrailViolation round %d: %s", round_num, gv.violations)
            warnings = gv.violations
            confidence = compute_confidence(current_output, intermediate, gv.violations)

            if any("law_refs" in v for v in gv.violations):
                patched = patch_missing_law_refs(current_output, intermediate)
                try:
                    safe_output = validate_final_output(
                        intent=intent,
                        final_output=patched,
                        intermediate_results=intermediate,
                        corpus=_corpus,
                    )
                    warnings = []
                    break
                except (GuardrailViolation, ValidationError):
                    current_output = patched

            if skip_citation and round_num == 1:
                patched = patch_missing_law_refs(current_output, intermediate)
                try:
                    safe_output = validate_final_output(
                        intent=intent,
                        final_output=patched,
                        intermediate_results=intermediate,
                        corpus=_corpus,
                    )
                    warnings = []
                    break
                except (GuardrailViolation, ValidationError):
                    pass

            if round_num <= MAX_CORRECTION_ROUNDS and not skip_citation:
                current_output = _citation_guard_correct(
                    intent=intent,
                    output=current_output,
                    violations=gv.violations,
                    intermediate=intermediate,
                    round_num=round_num,
                )
                current_output = _normalise_risk(current_output)
            else:
                logger.error(
                    "Guardrail correction exhausted after %d rounds",
                    MAX_CORRECTION_ROUNDS,
                )
                safe_output = {
                    "error": "guardrail_violation",
                    "violations": gv.violations,
                    "raw": current_output,
                }
                break

        except ValidationError as ve:
            logger.error("Pydantic validation failed on round %d: %s", round_num, ve)
            safe_output = {
                "error": "validation_error",
                "details": ve.errors(),
                "raw": current_output,
            }
            break

    if req.user_id and isinstance(safe_output, dict) and "error" not in safe_output:
        write_interaction_async(
            user_id=req.user_id,
            query=req.query,
            route=intent.value if hasattr(intent, "value") else str(intent),
            metadata={
                "persona": req.persona.value if hasattr(req.persona, "value") else str(req.persona),
                "session_id": req.session_id,
                "correlation_id": correlation_id,
            },
        )

    if isinstance(safe_output, dict) and "error" not in safe_output:
        set_faq_synthesis(req.query, safe_output)
        try:
            env_val = safe_output
            if isinstance(final_output, dict) and final_output.get("ready_envelope"):
                env_val = final_output
            set_envelope_cache(
                req.query,
                env_val,
                lang=lang,
                document_ids=_doc_ids,
                law_ids=_law_ids,
                domain=_domain,
                plan_profile=plan.plan_profile,
            )
        except Exception as e:
            logger.debug("envelope cache set skipped: %s", e)

    confidence = compute_confidence(final_output, intermediate, warnings or None)
    all_warnings = list(dict.fromkeys((warnings or []) + plateau_warnings))

    return OrchestratorResponse(
        intent=intent,
        persona=req.persona,
        raw_output=final_output,
        safe_output=safe_output,
        steps=plan.steps,
        warnings=all_warnings,
        intermediate=intermediate,
        correlation_id=correlation_id,
        timing_summary=trace.summary(),
        plan_profile=plan.plan_profile,
        confidence=confidence,
        retrieval_profile=(req.metadata or {}).get("retrieval_profile"),
        hybrid_stats=(req.metadata or {}).get("hybrid_stats"),
    )
