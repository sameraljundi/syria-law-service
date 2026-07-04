#!/usr/bin/env python3
"""Classify TMB (test–measure–build) failures into fix buckets.

Buckets:
  profile   — wrong doc in top-k; fusion / demote / prefer patterns
  data      — expected ID absent from corpus (needs human / ingest)
  intent    — journey intent mismatch
  graph     — missing graph tool / graph_facts
  refine    — wasteful refinement rounds
  latency   — p95 regression
  human     — LLM quality / empty body / needs human judgment
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Patterns that indicate a known hard-negative mis-rank (safe auto demote)
_CUSTOMS_RE = re.compile(r"CUSTOMS|جمارك|DOUBLE_TAX|ازدواج", re.I)
_TAX_EVASION_RE = re.compile(r"TAX_EVASION|تهرب", re.I)


def _matches_expected(doc_id: str, expected: List[str]) -> bool:
    upper = (doc_id or "").upper()
    return any(token.upper() in upper for token in expected)


def classify_live_failure(row: Dict[str, Any]) -> Dict[str, Any]:
    """Classify one live retrieval failure row from test_refinement_hybrid."""
    case_id = str(row.get("id") or row.get("case_id") or "")
    query = str(row.get("query") or "")
    expected = list(row.get("expected") or row.get("expected_doc_ids") or [])
    top = list(row.get("top_doc_ids") or [])
    query_class = str(row.get("query_class") or "")

    evidence = {
        "top_doc_ids": top[:5],
        "expected": expected,
        "query": query[:120],
        "query_class": query_class,
    }

    if not top:
        return {
            "tier": 1,
            "case_id": case_id,
            "query_class": query_class,
            "bucket": "data",
            "safe_auto": False,
            "action": "needs_human",
            "reason": "no_hits_returned",
            "evidence": evidence,
        }

    # Expected token never appears in any top hit → likely missing from corpus
    any_expected_in_top = any(_matches_expected(d, expected) for d in top)
    if not any_expected_in_top and expected:
        # Heuristic: if top is customs and expected is tax evasion → profile demote
        top_blob = " ".join(top)
        if _CUSTOMS_RE.search(top_blob) and (
            any("TAX" in str(e).upper() or "EVASION" in str(e).upper() for e in expected)
            or "tax" in query.lower()
            or "تهرب" in query
            or "عقوب" in query
        ):
            return {
                "tier": 1,
                "case_id": case_id,
                "query_class": query_class or "tax_rate_lookup",
                "bucket": "profile",
                "safe_auto": True,
                "action": "demote_customs",
                "reason": "customs_outranked_tax",
                "evidence": evidence,
            }
        return {
            "tier": 1,
            "case_id": case_id,
            "query_class": query_class,
            "bucket": "data",
            "safe_auto": False,
            "action": "needs_human",
            "reason": "expected_id_absent_from_top",
            "evidence": evidence,
        }

    # Expected present but not ranked well enough / hard-negative on top
    top0 = top[0] if top else ""
    if _CUSTOMS_RE.search(top0) and not _TAX_EVASION_RE.search(top0):
        return {
            "tier": 1,
            "case_id": case_id,
            "query_class": query_class or "tax_rate_lookup",
            "bucket": "profile",
            "safe_auto": True,
            "action": "demote_customs",
            "reason": "customs_top_hit",
            "evidence": evidence,
        }

    return {
        "tier": 1,
        "case_id": case_id,
        "query_class": query_class,
        "bucket": "profile",
        "safe_auto": True,
        "action": "boost_sparse_or_prefer",
        "reason": "expected_not_recall_at_5",
        "evidence": evidence,
    }


def classify_journey_failure(row: Dict[str, Any]) -> Dict[str, Any]:
    """Classify one journey result row from test_results.json."""
    case_id = str(row.get("name") or row.get("id") or row.get("query", "")[:40])
    query = str(row.get("query") or "")
    failed = list(row.get("failed") or [])
    failed_blob = " ".join(failed).lower()
    plan_profile = None
    tools: List[str] = []
    journey = row.get("journey") or {}
    if isinstance(journey, dict):
        plan_profile = journey.get("plan_profile")
        for step in journey.get("steps") or journey.get("intermediate") or []:
            if not isinstance(step, dict):
                continue
            tr = step.get("tool_result") or {}
            if tr.get("tool"):
                tools.append(str(tr["tool"]))

    evidence = {
        "failed": failed[:10],
        "query": query[:120],
        "plan_profile": plan_profile,
        "tools": tools[:10],
    }

    if any("intent mismatch" in f.lower() or "intent missing" in f.lower() for f in failed):
        return {
            "tier": 2,
            "case_id": case_id,
            "query_class": None,
            "bucket": "intent",
            "safe_auto": False,
            "action": "needs_human",
            "reason": "intent_mismatch",
            "evidence": evidence,
        }

    if "graph" in failed_blob or "graph_facts" in failed_blob:
        return {
            "tier": 2,
            "case_id": case_id,
            "query_class": "status_lifecycle",
            "bucket": "graph",
            "safe_auto": True,
            "action": "add_graph_pattern",
            "reason": "missing_graph_tool_or_facts",
            "evidence": evidence,
        }

    if "retrieval_id" in failed_blob:
        return {
            "tier": 2,
            "case_id": case_id,
            "query_class": None,
            "bucket": "profile",
            "safe_auto": True,
            "action": "boost_sparse_or_prefer",
            "reason": "retrieval_id_miss",
            "evidence": evidence,
        }

    if "empty body" in failed_blob or "safe_output.error" in failed_blob:
        return {
            "tier": 2,
            "case_id": case_id,
            "query_class": None,
            "bucket": "human",
            "safe_auto": False,
            "action": "needs_human",
            "reason": "answer_quality",
            "evidence": evidence,
        }

    # Wrong law but tools present → trusted facts candidate
    if tools and failed:
        return {
            "tier": 2,
            "case_id": case_id,
            "query_class": None,
            "bucket": "human",
            "safe_auto": True,
            "action": "add_trusted_fact_stub",
            "reason": "tools_ok_answer_wrong",
            "evidence": evidence,
        }

    return {
        "tier": 2,
        "case_id": case_id,
        "query_class": None,
        "bucket": "human",
        "safe_auto": False,
        "action": "needs_human",
        "reason": "unclassified_journey_failure",
        "evidence": evidence,
    }


def classify_refine_waste(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """From analyze_refinement report, emit refine-bucket failures."""
    out: List[Dict[str, Any]] = []
    wasteful = int(report.get("wasteful_refinement") or 0)
    if wasteful <= 0:
        return out
    by_intent = report.get("by_intent") or {}
    for intent, stats in by_intent.items():
        if not isinstance(stats, dict):
            continue
        if int(stats.get("wasteful") or 0) <= 0:
            continue
        out.append({
            "tier": 2,
            "case_id": f"refine:{intent}",
            "query_class": None,
            "bucket": "refine",
            "safe_auto": True,
            "action": "tighten_refinement",
            "reason": "wasteful_refinement",
            "evidence": {"intent": intent, **stats},
        })
    return out


def classify_all(
    *,
    live_report: Optional[Dict[str, Any]] = None,
    journey_report: Optional[Dict[str, Any]] = None,
    refine_report: Optional[Dict[str, Any]] = None,
    offline_hard_neg: Optional[List[str]] = None,
    graph_failures: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Build full failure manifest entries."""
    failures: List[Dict[str, Any]] = []

    if live_report:
        for row in live_report.get("failures") or []:
            if isinstance(row, dict):
                failures.append(classify_live_failure(row))

    if journey_report:
        for row in journey_report.get("results") or []:
            if isinstance(row, dict) and not row.get("ok"):
                failures.append(classify_journey_failure(row))

    if refine_report:
        failures.extend(classify_refine_waste(refine_report))

    for hid in offline_hard_neg or []:
        failures.append({
            "tier": 0,
            "case_id": hid,
            "query_class": "tax_rate_lookup",
            "bucket": "profile",
            "safe_auto": True,
            "action": "demote_customs",
            "reason": "offline_hard_negative",
            "evidence": {"id": hid},
        })

    for gid in graph_failures or []:
        failures.append({
            "tier": 0,
            "case_id": gid,
            "query_class": "status_lifecycle",
            "bucket": "graph",
            "safe_auto": True,
            "action": "add_graph_pattern",
            "reason": "offline_graph_eval",
            "evidence": {"id": gid},
        })

    return failures


def pick_next_patch(failures: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Pick one safe auto-applicable failure for this iteration."""
    priority = [
        "demote_customs",
        "boost_sparse_or_prefer",
        "add_graph_pattern",
        "tighten_refinement",
        "add_trusted_fact_stub",
    ]
    for action in priority:
        for f in failures:
            if f.get("safe_auto") and f.get("action") == action:
                return f
    return None
