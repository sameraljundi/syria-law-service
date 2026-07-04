"""Bounded Retrieve → Synthesize → Verify → Refine loop for difficult legal queries."""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from orchestrator.cache import set_retrieval_cache
from orchestrator.guardrails import GuardrailViolation, compute_confidence, validate_final_output
from orchestrator.planner import Plan, build_plan
from orchestrator.schemas import Intent, OrchestratorRequest
from orchestrator.tracing import QueryTrace
from tools.agent_policies import (
    should_extra_round,
    should_reformulate,
    should_skip_retrieval,
    targeted_query,
)
from tools.domain_config import detect_domain
from tools.hybrid_retrieval import classify_retrieval_profile
from tools.refinement_config import amended_query_regex, min_confidence_exit, refinement_limits_from_config
from tools.rag_search import access_tiers_from_metadata, search_with_stats

logger = logging.getLogger(__name__)

REFINE_LATENCY_BUDGET_MS = int(os.getenv("REFINE_LATENCY_BUDGET_MS", "45000"))
_AMENDED_RE = amended_query_regex()
_LAW_NUM_RE = re.compile(r"(?:law|قانون)\s*#?\s*(\d+)", re.I)
_ARTICLE_NUM_RE = re.compile(r"(?:article|مادة)\s*#?\s*(\d+)", re.I)

_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}


def _observe_stop(intent: Intent, stop_reason: str) -> None:
    try:
        from orchestrator.metrics import observe_refinement_stop
        intent_name = intent.value if hasattr(intent, "value") else str(intent)
        observe_refinement_stop(intent_name, stop_reason)
    except Exception:
        pass


def should_run_refinement(intent: Intent, query: str, plan_profile: str) -> bool:
    if plan_profile == "light" and intent not in (Intent.LAW_LOOKUP,):
        return False
    if intent in (Intent.LEGAL_ANALYSIS, Intent.LAW_LOOKUP, Intent.COMPLIANCE_CHECK):
        return True
    return bool(_AMENDED_RE.search(query))


def refinement_limits(intent: Intent, plan_profile: str, query: str) -> tuple[int, int]:
    """Return (max_rounds, latency_budget_ms) for intent class."""
    intent_name = intent.value if hasattr(intent, "value") else str(intent)
    return refinement_limits_from_config(intent_name, plan_profile, query)


def _doc_ids_from_hits(hits: List[Dict]) -> set[str]:
    ids: set[str] = set()
    for hit in hits or []:
        if not isinstance(hit, dict):
            continue
        pl = hit.get("payload") or {}
        did = pl.get("document_id") or pl.get("doc_id")
        if did:
            ids.add(str(did))
    return ids


def _hybrid_stats_from_intermediate(intermediate: List[Dict]) -> Dict[str, int]:
    for step in reversed(intermediate):
        tr = (step or {}).get("tool_result") or {}
        if tr.get("tool") == "rag_search":
            return {
                "dense_count": int(tr.get("dense_count") or 0),
                "sparse_count": int(tr.get("sparse_count") or 0),
            }
    return {"dense_count": 0, "sparse_count": 0}


def refine_query_with_profile(
    original: str,
    intermediate: List[Dict],
    profile: str,
) -> str:
    """Profile-aware query refinement for next retrieval round."""
    hits: List[Dict] = []
    for step in intermediate:
        tr = (step or {}).get("tool_result") or {}
        if tr.get("tool") == "rag_search":
            hits.extend(tr.get("hits") or [])

    if profile == "lexical_heavy":
        tokens: List[str] = []
        law_m = _LAW_NUM_RE.search(original)
        art_m = _ARTICLE_NUM_RE.search(original)
        if law_m:
            tokens.append(f"law {law_m.group(1)}")
        if art_m:
            tokens.append(f"article {art_m.group(1)}")
        for h in hits[:3]:
            pl = (h or {}).get("payload") or {}
            ln = pl.get("law_number")
            art = pl.get("article_number")
            if ln:
                tokens.append(f"law {ln}")
            if art and str(art) != "overview":
                tokens.append(f"article {art}")
        if tokens:
            return f"{original} — {' '.join(dict.fromkeys(tokens))}"
        return f"{original} Syrian law statute article number"

    titles: List[str] = []
    for h in hits[:3]:
        pl = (h or {}).get("payload") or {}
        t = pl.get("title_en") or pl.get("title_ar") or pl.get("document_id")
        if t:
            titles.append(str(t))
    if titles:
        return f"{original} — focus on: {', '.join(titles[:2])}"
    return f"{original} Syrian law statute article"


def _expand_query_from_graph(intermediate: List[Dict], base_query: str) -> str:
    extras: List[str] = []
    for step in intermediate:
        tr = (step or {}).get("tool_result") or {}
        tool = tr.get("tool")
        if tool == "check_law_status" and tr.get("status"):
            extras.append(f"law status {tr.get('status')}")
        elif tool == "get_amendment_chain":
            chain = tr.get("chain") or []
            if chain:
                extras.append("amendment chain")
    if extras:
        return f"{base_query} — focus: {', '.join(dict.fromkeys(extras))}"
    return base_query


def run_refinement_loop(
    req: OrchestratorRequest,
    intent: Intent,
    plan: Plan,
    trace: QueryTrace,
    intermediate: List[Dict],
    final_output: Dict[str, Any],
    *,
    refine_query_fn: Callable[[str, List[Dict], str], str],
    normalise_fn: Callable[[Dict[str, Any]], Dict[str, Any]],
    execute_plan_fn: Callable,
    corpus: Any,
) -> Tuple[List[Dict], Dict[str, Any], Plan, List[Dict]]:
    refinement_records: List[Dict] = []
    intent_val = intent.value if hasattr(intent, "value") else str(intent)
    if should_skip_retrieval(
        plan_profile=plan.plan_profile,
        intent=intent_val,
        intermediate=intermediate,
    ):
        record = {
            "step": "refinement_round",
            "round": 0,
            "stop_reason": "skip_retrieval_policy",
            "confidence": compute_confidence(final_output, intermediate),
        }
        refinement_records.append(record)
        intermediate.append(record)
        _observe_stop(intent, "skip_retrieval_policy")
        return intermediate, final_output, plan, refinement_records

    if not should_run_refinement(intent, req.query, plan.plan_profile):
        return intermediate, final_output, plan, refinement_records

    max_rounds, latency_budget_ms = refinement_limits(intent, plan.plan_profile, req.query)
    prior_doc_ids = _doc_ids_from_hits(plan.retrieval_hits)
    round_num = 0
    extra_rounds_used = 0
    confidence = compute_confidence(final_output, intermediate)
    exit_threshold = min_confidence_exit(intent_val)

    # Budget nearly exhausted → force concise envelope (no more LLM-heavy rounds)
    budget_force_concise = False

    while (
        round_num < max_rounds
        and (
            _CONFIDENCE_RANK.get(confidence, 0) < _CONFIDENCE_RANK.get(exit_threshold, 1)
            or should_extra_round(
                confidence=confidence,
                final_output=final_output,
                extra_rounds_used=extra_rounds_used,
            )
        )
    ):
        elapsed_ms = trace.summary().get("total_ms", 0)
        if elapsed_ms >= latency_budget_ms * 0.85 and not budget_force_concise:
            budget_force_concise = True
            if isinstance(final_output, dict):
                final_output = dict(final_output)
                final_output["ready_envelope"] = True
                final_output["_budget_concise"] = True
                if not (final_output.get("summary_en") or final_output.get("summary_ar")):
                    final_output["summary_en"] = (
                        final_output.get("answer_en") or final_output.get("answer_ar") or ""
                    )[:400]
        if elapsed_ms >= latency_budget_ms:
            record = {
                "step": "refinement_round",
                "round": round_num,
                "stop_reason": "latency_budget",
                "confidence": confidence,
                "elapsed_ms": elapsed_ms,
            }
            refinement_records.append(record)
            intermediate.append(record)
            _observe_stop(intent, "latency_budget")
            trace.record_step(step_id=900 + round_num, agent_name="RefinementLoop", tool_name=None, extra=record)
            break

        round_num += 1
        stats = _hybrid_stats_from_intermediate(intermediate)
        profile = classify_retrieval_profile(stats["dense_count"], stats["sparse_count"])
        if (req.metadata or {}).get("retrieval_profile"):
            profile = str(req.metadata["retrieval_profile"])

        # Targeted retrieval from agent critique (one narrow query, not full restart)
        conf_ok = _CONFIDENCE_RANK.get(confidence, 0) >= _CONFIDENCE_RANK.get(exit_threshold, 1)
        targeted = targeted_query(req.query, final_output)
        if conf_ok:
            extra_rounds_used += 1
        if targeted:
            refined_q = targeted
        elif should_reformulate(
            intermediate=intermediate,
            rounds_remaining=max_rounds - round_num + 1,
        ):
            refined_q = refine_query_fn(req.query, intermediate, profile)
            refined_q = _expand_query_from_graph(intermediate, refined_q)
        else:
            refined_q = refine_query_fn(req.query, intermediate, profile)
            refined_q = _expand_query_from_graph(intermediate, refined_q)
        domain = detect_domain(refined_q)
        intent_val = intent.value if hasattr(intent, "value") else str(intent)
        tiers = access_tiers_from_metadata(req.metadata or {})

        new_hits, hybrid_stats = search_with_stats(
            query=refined_q,
            domain=domain,
            access_tiers=tiers,
            intent=intent_val,
        )
        new_ids = _doc_ids_from_hits(new_hits)
        added_ids = new_ids - prior_doc_ids
        if not added_ids and round_num >= 1:
            record = {
                "step": "refinement_round",
                "round": round_num,
                "query": refined_q,
                "stop_reason": "no_new_hits",
                "confidence": confidence,
                "hit_count": len(new_hits),
                "retrieval_profile": profile,
            }
            refinement_records.append(record)
            intermediate.append(record)
            _observe_stop(intent, "no_new_hits")
            trace.record_step(
                step_id=900 + round_num,
                agent_name="RefinementLoop",
                tool_name="rag_search",
                hit_count=len(new_hits),
                extra=record,
            )
            break
        prior_doc_ids |= new_ids

        saved_cid = plan.correlation_id
        plan.retrieval_hits = new_hits
        set_retrieval_cache(refined_q, intent_val, domain, new_hits)
        plan = build_plan(
            intent=intent,
            req=req,
            retrieval_hits=new_hits,
            plan_profile=plan.plan_profile,
        )
        plan.correlation_id = saved_cid or (req.metadata or {}).get("correlation_id")
        if req.metadata is not None:
            req.metadata["retrieval_profile"] = classify_retrieval_profile(
                hybrid_stats.get("dense_count", 0),
                hybrid_stats.get("sparse_count", 0),
            )
            req.metadata["hybrid_stats"] = hybrid_stats

        intermediate, final_output = execute_plan_fn(plan, trace=trace)
        final_output = normalise_fn(final_output)

        violations: List[str] = []
        try:
            validate_final_output(
                intent=intent,
                final_output=final_output,
                intermediate_results=intermediate,
                corpus=corpus,
            )
        except GuardrailViolation as gv:
            violations = list(gv.violations)

        new_confidence = compute_confidence(final_output, intermediate, violations)
        record = {
            "step": "refinement_round",
            "round": round_num,
            "query": refined_q,
            "confidence": new_confidence,
            "hit_count": len(new_hits),
            "violations": violations,
            "retrieval_profile": profile,
            "dense_count": hybrid_stats.get("dense_count"),
            "sparse_count": hybrid_stats.get("sparse_count"),
        }
        if _CONFIDENCE_RANK.get(new_confidence, 0) >= _CONFIDENCE_RANK.get(exit_threshold, 1):
            confidence = new_confidence
            record["stop_reason"] = "min_confidence_exit"
            _observe_stop(intent, "min_confidence_exit")
            refinement_records.append(record)
            intermediate.append(record)
            trace.record_step(
                step_id=900 + round_num,
                agent_name="RefinementLoop",
                tool_name="rag_search",
                hit_count=len(new_hits),
                extra=record,
            )
            break
        if _CONFIDENCE_RANK.get(new_confidence, 0) > _CONFIDENCE_RANK.get(confidence, 0):
            record["stop_reason"] = "confidence_improved"
            _observe_stop(intent, "confidence_improved")
        refinement_records.append(record)
        intermediate.append(record)
        trace.record_step(
            step_id=900 + round_num,
            agent_name="RefinementLoop",
            tool_name="rag_search",
            hit_count=len(new_hits),
            extra=record,
        )
        confidence = new_confidence

    if round_num >= max_rounds and _CONFIDENCE_RANK.get(confidence, 0) < _CONFIDENCE_RANK.get(exit_threshold, 1) and refinement_records:
        if "stop_reason" not in refinement_records[-1]:
            refinement_records[-1]["stop_reason"] = "max_rounds"
            _observe_stop(intent, "max_rounds")
            if intermediate and intermediate[-1].get("step") == "refinement_round":
                intermediate[-1]["stop_reason"] = "max_rounds"

    return intermediate, final_output, plan, refinement_records
