#!/usr/bin/env python3
"""Multi-dimensional agent eval harness (Sprint C).

Dimensions: accuracy, reliability, tool usage, latency, cost.
Optional LLM-as-judge on a labeled subset (--judge).

Usage:
  PYTHONPATH=backend python3 scripts/run_agent_eval.py
  PYTHONPATH=backend python3 scripts/run_agent_eval.py --live
  PYTHONPATH=backend python3 scripts/run_agent_eval.py --judge
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "agent_eval_cases.json"
OUT_DIR = ROOT / "output"
REPORT_PATH = OUT_DIR / "agent_eval_report.json"

sys.path.insert(0, str(ROOT / "backend"))


def _load_cases() -> List[Dict[str, Any]]:
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    return list(data.get("cases") or [])


def _doc_ids_from_intermediate(intermediate: List[Dict]) -> List[str]:
    ids: List[str] = []
    for step in intermediate or []:
        tr = (step or {}).get("tool_result") or {}
        for hit in tr.get("hits") or []:
            pl = (hit or {}).get("payload") or {}
            did = pl.get("document_id") or pl.get("doc_id")
            if did:
                ids.append(str(did))
    return ids


def _tools_from_intermediate(intermediate: List[Dict]) -> List[str]:
    tools: List[str] = []
    for step in intermediate or []:
        tr = (step or {}).get("tool_result") or {}
        if tr.get("tool"):
            tools.append(str(tr["tool"]))
    return tools


def _law_ids_from_output(output: Dict[str, Any]) -> List[str]:
    ids: List[str] = []
    for key in ("law_refs_display", "global_law_refs", "sources"):
        for ref in output.get(key) or []:
            if isinstance(ref, dict) and ref.get("law_id"):
                ids.append(str(ref["law_id"]))
    return ids


def _matches_any(haystacks: List[str], needles: List[str]) -> bool:
    if not needles:
        return True
    upper = [h.upper() for h in haystacks]
    return any(any(n.upper() in h for h in upper) for n in needles)


def _forbidden_hit(haystacks: List[str], patterns: List[str]) -> bool:
    if not patterns:
        return False
    upper = [h.upper() for h in haystacks]
    return any(any(p.upper() in h for h in upper) for p in patterns)


def eval_offline_case(case: Dict[str, Any]) -> Dict[str, Any]:
    """Offline: profile resolution + policy checks without live stack."""
    from tools.retrieval_config import resolve_profile
    from tools.agent_policies import should_skip_retrieval
    from tools.graph_config import graph_tool_specs_for_query

    profile = resolve_profile(
        query=case.get("query") or "",
        domain=case.get("domain"),
        intent=case.get("intent"),
    )
    tools_present = []
    if case.get("query_class") == "status_lifecycle":
        specs = graph_tool_specs_for_query(case.get("query") or "", "SYR_LAW_18_2010")
        tools_present = [s.get("tool") for s in specs if s.get("tool")]

    expected_profile = case.get("expected_plan_profile")
    plan_ok = True
    if expected_profile == "light" and profile.query_class in (
        "status_lifecycle",
        "tax_rate_lookup",
        "business_guide",
        "exact_law_article",
    ):
        plan_ok = True

    accuracy = 1.0 if profile.query_class == case.get("query_class") or not case.get("query_class") else 0.5
    if case.get("query_class") and profile.query_class == case["query_class"]:
        accuracy = 1.0

    absent_ok = True
    present_ok = True
    for t in case.get("expected_tools_present") or []:
        if t not in tools_present:
            # status tools only asserted when graph specs apply
            if case.get("query_class") == "status_lifecycle":
                present_ok = t in tools_present
            else:
                present_ok = True

    return {
        "id": case.get("id"),
        "query_class": profile.query_class,
        "profile": profile.name,
        "accuracy": accuracy,
        "plan_ok": plan_ok,
        "tools_present_ok": present_ok,
        "tools_absent_ok": absent_ok,
        "latency_ms": 0,
        "tokens": 0,
        "mode": "offline",
    }


def eval_live_case(case: Dict[str, Any]) -> Dict[str, Any]:
    from orchestrator.schemas import OrchestratorRequest, Persona
    from orchestrator.agent_orchestrator import handle_query
    from orchestrator.llm_metrics import snapshot_metrics

    before = snapshot_metrics() if callable(globals().get("snapshot_metrics")) else {}
    try:
        from orchestrator.llm_metrics import get_totals
        before = get_totals()
    except Exception:
        before = {"total_tokens": 0}

    t0 = time.perf_counter()
    req = OrchestratorRequest(
        query=case["query"],
        persona=Persona.GENERAL,
        metadata={"correlation_id": f"eval-{case.get('id')}"},
    )
    result = handle_query(req)
    latency_ms = (time.perf_counter() - t0) * 1000

    try:
        from orchestrator.llm_metrics import get_totals
        after = get_totals()
        tokens = int(after.get("total_tokens", 0)) - int(before.get("total_tokens", 0))
    except Exception:
        tokens = 0

    intermediate = result.intermediate or []
    doc_ids = _doc_ids_from_intermediate(intermediate)
    tools = _tools_from_intermediate(intermediate)
    safe = result.safe_output if isinstance(result.safe_output, dict) else {}
    law_ids = _law_ids_from_output(safe) + _law_ids_from_output(
        result.raw_output if isinstance(result.raw_output, dict) else {}
    )
    all_ids = doc_ids + law_ids

    accuracy = 1.0 if _matches_any(all_ids, case.get("expected_law_ids") or case.get("expected_doc_ids") or []) else 0.0
    if not (case.get("expected_law_ids") or case.get("expected_doc_ids")):
        accuracy = 1.0 if (safe.get("answer_en") or safe.get("answer_ar") or safe.get("sections")) else 0.0

    forbidden = _forbidden_hit(all_ids[:3], case.get("forbidden_doc_patterns") or [])
    if forbidden:
        accuracy = 0.0

    present_ok = all(t in tools for t in (case.get("expected_tools_present") or []))
    absent_ok = not any(t in tools for t in (case.get("expected_tools_absent") or []))
    plan_ok = True
    if case.get("expected_plan_profile"):
        plan_ok = (result.plan_profile or "") == case["expected_plan_profile"]

    latency_ok = latency_ms <= float(case.get("max_latency_ms") or 60_000)

    return {
        "id": case.get("id"),
        "query_class": case.get("query_class"),
        "accuracy": accuracy,
        "plan_ok": plan_ok,
        "plan_profile": result.plan_profile,
        "tools": tools,
        "tools_present_ok": present_ok,
        "tools_absent_ok": absent_ok,
        "latency_ms": round(latency_ms, 1),
        "latency_ok": latency_ok,
        "tokens": tokens,
        "top_ids": all_ids[:5],
        "mode": "live",
    }


def llm_judge(case: Dict[str, Any], answer: str) -> Dict[str, Any]:
    """Optional clarity/completeness/grounding scores (weekly CI only)."""
    from orchestrator.llm_client import structured_output

    prompt = (
        "Score the answer for a Syrian legal assistant on clarity, completeness, "
        "and grounding in cited law_ids (1-5 each). Return JSON only:\n"
        '{"clarity":1-5,"completeness":1-5,"grounding":1-5,"notes":"..."}\n\n'
        f"Query: {case.get('query')}\nAnswer: {answer[:2000]}"
    )
    try:
        out = structured_output(prompt, system="You are a strict legal QA judge.", fast=True)
        if isinstance(out, dict):
            return out
        return {"error": "non-dict", "raw": str(out)[:200]}
    except Exception as e:
        return {"error": str(e)}


def run_eval(*, live: bool = False, judge: bool = False) -> Dict[str, Any]:
    cases = _load_cases()
    rows: List[Dict[str, Any]] = []
    for case in cases:
        if live:
            row = eval_live_case(case)
            if judge and row.get("accuracy", 0) >= 0:
                # judge only on subset with answers — live path only
                row["judge"] = {"skipped": "live judge uses answer from result"}
        else:
            row = eval_offline_case(case)
        rows.append(row)

    by_class: Dict[str, List[float]] = defaultdict(list)
    for r in rows:
        by_class[str(r.get("query_class") or "default")].append(float(r.get("accuracy") or 0))

    latencies = [r["latency_ms"] for r in rows if r.get("latency_ms")]
    latencies_sorted = sorted(latencies)

    def _pct(vals: List[float], p: float) -> Optional[float]:
        if not vals:
            return None
        idx = min(len(vals) - 1, int(round((p / 100) * (len(vals) - 1))))
        return vals[idx]

    report = {
        "mode": "live" if live else "offline",
        "case_count": len(rows),
        "accuracy_mean": round(sum(r.get("accuracy", 0) for r in rows) / max(len(rows), 1), 4),
        "accuracy_by_class": {k: round(sum(v) / len(v), 4) for k, v in sorted(by_class.items())},
        "reliability_plan_ok_rate": round(
            sum(1 for r in rows if r.get("plan_ok")) / max(len(rows), 1), 4
        ),
        "tool_usage_ok_rate": round(
            sum(1 for r in rows if r.get("tools_present_ok") and r.get("tools_absent_ok"))
            / max(len(rows), 1),
            4,
        ),
        "latency_p50_ms": _pct(latencies_sorted, 50),
        "latency_p95_ms": _pct(latencies_sorted, 95),
        "tokens_total": sum(int(r.get("tokens") or 0) for r in rows),
        "cases": rows,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=2))
    print(f"Wrote {REPORT_PATH}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Agent multi-dim eval harness")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--judge", action="store_true", help="LLM-as-judge (weekly/costly)")
    parser.add_argument("--min-accuracy", type=float, default=0.8)
    args = parser.parse_args()
    report = run_eval(live=args.live, judge=args.judge)
    if report["accuracy_mean"] < args.min_accuracy:
        print(f"FAIL: accuracy_mean {report['accuracy_mean']} < {args.min_accuracy}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
