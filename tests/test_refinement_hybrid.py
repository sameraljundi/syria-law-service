"""Unit tests and offline eval harness for hybrid retrieval fusion and refinement loop."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
FIXTURES_V1 = Path(__file__).resolve().parent / "fixtures" / "retrieval_labels.json"
FIXTURES_V2 = Path(__file__).resolve().parent / "fixtures" / "retrieval_labels_v2.json"
FIXTURES = FIXTURES_V2 if FIXTURES_V2.is_file() else FIXTURES_V1
BASELINE_OFFLINE = ROOT / "tests" / "baselines" / "retrieval_recall.json"
BASELINE_LIVE = ROOT / "tests" / "baselines" / "retrieval_recall_live.json"

sys.path.insert(0, str(ROOT / "backend"))

from tools.hybrid_fusion import (  # noqa: E402
    classify_retrieval_profile,
    fuse_ranklists,
    reciprocal_rank_fusion,
)
from tools.retrieval_config import (  # noqa: E402
    apply_doc_pattern_scores,
    resolve_profile,
)


def _hit(doc_id: str, score: float = 0.8) -> Dict:
    return {"payload": {"document_id": doc_id}, "score": score}


def _doc_ids_from_results(hits: List[Dict]) -> List[str]:
    ids: List[str] = []
    for h in hits:
        pl = h.get("payload") or {}
        did = pl.get("document_id") or pl.get("doc_id")
        if did:
            ids.append(str(did))
    return ids


def _matches_expected(doc_id: str, expected: List[str]) -> bool:
    upper = doc_id.upper()
    return any(token.upper() in upper for token in expected)


def recall_at_k(hits: List[Dict], expected: List[str], k: int = 5) -> float:
    top = _doc_ids_from_results(hits[:k])
    if not expected:
        return 0.0
    return 1.0 if any(_matches_expected(d, expected) for d in top) else 0.0


def ndcg_at_k(hits: List[Dict], expected: List[str], k: int = 5) -> float:
    top = _doc_ids_from_results(hits[:k])
    dcg = 0.0
    for i, doc_id in enumerate(top):
        rel = 1.0 if _matches_expected(doc_id, expected) else 0.0
        dcg += rel / math.log2(i + 2)
    return dcg  # single relevant doc → max idcg = 1


def eval_offline_case(case: Dict, *, k: int = 60) -> Dict[str, Any]:
    dense_ids = case.get("mock_dense")
    sparse_ids = case.get("mock_sparse")
    if dense_ids is None and sparse_ids is None:
        raise ValueError(f"Case {case.get('id')} missing mock_dense/mock_sparse for offline eval")
    dense_ids = dense_ids or []
    sparse_ids = sparse_ids if sparse_ids is not None else []
    dense = [_hit(d, 0.9 - i * 0.05) for i, d in enumerate(dense_ids)]
    sparse = [_hit(d, 0.85 - i * 0.05) for i, d in enumerate(sparse_ids)]
    profile = resolve_profile(
        intent=case.get("intent"),
        domain=case.get("domain"),
        query=case.get("query") or "",
        collections=case.get("collections"),
    )
    if dense and sparse:
        fused = fuse_ranklists(
            dense,
            sparse,
            k=k,
            dense_weight=profile.dense_weight,
            sparse_weight=profile.sparse_weight,
        )
    else:
        fused = dense or sparse
    if profile.demote_doc_patterns or profile.prefer_doc_patterns:
        fused = apply_doc_pattern_scores(
            fused,
            demote=profile.demote_doc_patterns,
            prefer=profile.prefer_doc_patterns,
        )
    expected = case.get("expected_doc_ids") or []
    result: Dict[str, Any] = {
        "recall_at_5": recall_at_k(fused, expected, 5),
        "ndcg_at_5": ndcg_at_k(fused, expected, 5),
        "case_id": case.get("id"),
        "profile": profile.name,
        "query_class": profile.query_class,
    }
    # Hard negatives must not be the sole top hit when expected is present
    hard_neg = case.get("hard_negative") or []
    if hard_neg and fused:
        top_id = (_doc_ids_from_results(fused[:1]) or [""])[0]
        result["hard_negative_ok"] = not any(hn.upper() in top_id.upper() for hn in hard_neg)
    if case.get("expect_graph_tool"):
        from tools.graph_config import graph_tool_specs_for_query
        doc_id = (dense_ids[0] if dense_ids else sparse_ids[0] if sparse_ids else "")
        specs = graph_tool_specs_for_query(case.get("query", ""), doc_id)
        result["graph_tool_ok"] = len(specs) > 0
    if case.get("expect_graph_facts"):
        from tools.graph_config import status_regex
        result["graph_facts_ok"] = bool(status_regex().search(case.get("query", "")))
    return result


def eval_live_case(case: Dict) -> Dict[str, Any]:
    from tools.hybrid_retrieval import hybrid_search

    result = hybrid_search(case["query"], domain=case.get("domain"), limit=5)
    expected = case.get("expected_doc_ids") or []
    top_ids = _doc_ids_from_results(result.hits[:5])
    return {
        "recall_at_5": recall_at_k(result.hits, expected, 5),
        "ndcg_at_5": ndcg_at_k(result.hits, expected, 5),
        "dense_count": result.dense_count,
        "sparse_count": result.sparse_count,
        "top_doc_ids": top_ids,
        "case_id": case.get("id"),
        "expected_doc_ids": expected,
    }


def _baseline_path(*, live: bool) -> Path:
    return BASELINE_LIVE if live else BASELINE_OFFLINE


def run_eval_labels(*, live: bool = False, sweep_k: bool = False) -> Dict[str, Any]:
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    cases = data.get("cases", [])
    k_values = [30, 60, 90] if sweep_k else [int(os.getenv("HYBRID_RRF_K", "60"))]

    if sweep_k:
        best = {"k": 60, "recall": 0.0}
        for k in k_values:
            os.environ["HYBRID_RRF_K"] = str(k)
            recalls = [eval_offline_case(c, k=k)["recall_at_5"] for c in cases if c.get("mock_dense") is not None or c.get("mock_sparse") is not None]
            if not recalls:
                recalls = [eval_offline_case(c, k=k)["recall_at_5"] for c in cases]
            avg = sum(recalls) / max(len(recalls), 1)
            if avg >= best["recall"]:
                best = {"k": k, "recall": avg}
        print(json.dumps({"rrf_sweep": best}, indent=2))
        return best

    recalls: List[float] = []
    ndcgs: List[float] = []
    case_details: List[Dict[str, Any]] = []
    live_failures: List[Dict[str, Any]] = []
    graph_failures: List[str] = []
    hard_neg_failures: List[str] = []
    by_class: Dict[str, List[float]] = {}

    for case in cases:
        if live:
            metrics = eval_live_case(case)
            case_details.append(metrics)
            if metrics["recall_at_5"] < 1.0:
                live_failures.append({
                    "id": metrics.get("case_id") or case.get("id"),
                    "query": case.get("query", "")[:80],
                    "expected": metrics.get("expected_doc_ids"),
                    "top_doc_ids": metrics.get("top_doc_ids"),
                })
        else:
            metrics = eval_offline_case(case)
            if case.get("expect_graph_tool") and not metrics.get("graph_tool_ok"):
                graph_failures.append(str(case.get("id")))
            if case.get("expect_graph_facts") and not metrics.get("graph_facts_ok"):
                graph_failures.append(f"{case.get('id')}:facts")
            if metrics.get("hard_negative_ok") is False:
                hard_neg_failures.append(str(case.get("id")))
        recalls.append(metrics["recall_at_5"])
        ndcgs.append(metrics["ndcg_at_5"])
        qclass = metrics.get("query_class") or case.get("query_class") or "default"
        by_class.setdefault(qclass, []).append(metrics["recall_at_5"])

    if graph_failures:
        print(f"FAIL: graph eval cases: {graph_failures}", file=sys.stderr)
        return {"case_count": len(cases), "recall_at_5": 0, "ndcg_at_5": 0, "graph_failures": graph_failures}
    if hard_neg_failures:
        print(f"FAIL: hard-negative cases: {hard_neg_failures}", file=sys.stderr)
        return {
            "case_count": len(cases),
            "recall_at_5": 0,
            "ndcg_at_5": 0,
            "hard_neg_failures": hard_neg_failures,
        }

    if live and live_failures:
        print("LIVE_RECALL_FAILURES:", file=sys.stderr)
        for row in live_failures:
            print(json.dumps(row, ensure_ascii=False), file=sys.stderr)

    report = {
        "case_count": len(cases),
        "recall_at_5": round(sum(recalls) / max(len(recalls), 1), 4),
        "ndcg_at_5": round(sum(ndcgs) / max(len(ndcgs), 1), 4),
        "live": live,
        "mode": "live" if live else "offline",
        "hybrid_rrf_k": int(os.getenv("HYBRID_RRF_K", "60")),
        "hybrid_fusion": os.getenv("HYBRID_FUSION", "rrf"),
        "recall_by_class": {
            cls: round(sum(vals) / max(len(vals), 1), 4) for cls, vals in sorted(by_class.items())
        },
    }
    if live:
        report["failures"] = live_failures
    print(json.dumps(report, indent=2))
    return report


def check_baseline(report: Dict[str, Any], *, live: bool = False) -> int:
    path = _baseline_path(live=live)
    if not path.is_file():
        print(f"WARN: no baseline at {path}", file=sys.stderr)
        return 0
    baseline = json.loads(path.read_text(encoding="utf-8"))
    base_recall = baseline.get("recall_at_5")
    if base_recall is None:
        print(f"WARN: baseline {path.name} has no recall_at_5 — run with --write-baseline after live eval", file=sys.stderr)
        return 0
    floor_recall = base_recall * 0.9
    if report.get("recall_at_5", 0) < floor_recall:
        print(
            f"FAIL: recall@5 {report['recall_at_5']} < 90% of baseline {base_recall} ({path.name})",
            file=sys.stderr,
        )
        return 1
    base_ndcg = baseline.get("ndcg_at_5")
    if base_ndcg is not None:
        floor_ndcg = base_ndcg * 0.9
        if report.get("ndcg_at_5", 0) < floor_ndcg:
            print(
                f"FAIL: ndcg@5 {report['ndcg_at_5']} < 90% of baseline {base_ndcg} ({path.name})",
                file=sys.stderr,
            )
            return 1
    print(f"PASS: retrieval recall baseline ({path.name})")
    return 0


def write_baseline(report: Dict[str, Any], *, live: bool = False) -> None:
    path = _baseline_path(live=live)
    payload = {
        "mode": "live" if live else "offline",
        "recall_at_5": report.get("recall_at_5"),
        "ndcg_at_5": report.get("ndcg_at_5"),
        "hybrid_rrf_k": report.get("hybrid_rrf_k", int(os.getenv("HYBRID_RRF_K", "60"))),
        "hybrid_fusion": report.get("hybrid_fusion", os.getenv("HYBRID_FUSION", "rrf")),
        "case_count": report.get("case_count"),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote baseline {path}")


def test_rrf_merges_distinct_lists():
    dense = [{"payload": {"document_id": "A"}, "score": 0.9}]
    sparse = [{"payload": {"document_id": "B"}, "score": 0.7}]
    fused = reciprocal_rank_fusion([dense, sparse])
    ids = [(h.get("payload") or {}).get("document_id") for h in fused]
    assert ids == ["A", "B"]


def test_rrf_boosts_overlap():
    dense = [{"payload": {"document_id": "A"}, "score": 0.5}]
    sparse = [{"payload": {"document_id": "A"}, "score": 0.8}]
    fused = reciprocal_rank_fusion([dense, sparse])
    assert len(fused) == 1
    assert fused[0].get("_rrf_score", 0) > 0


def test_acl_forbidden_doc_not_in_fusion():
    """RRF only fuses pre-filtered lists; forbidden doc must not appear if absent from inputs."""
    dense = [{"payload": {"document_id": "PUBLIC_OK", "access_tier": "public"}, "score": 0.9}]
    sparse = [{"payload": {"document_id": "PUBLIC_OK2"}, "score": 0.8}]
    fused = fuse_ranklists(dense, sparse)
    ids = _doc_ids_from_results(fused)
    assert "FORBIDDEN_TENANT_DOC" not in ids


def test_classify_retrieval_profile():
    assert classify_retrieval_profile(1, 5) == "lexical_heavy"
    assert classify_retrieval_profile(8, 1) == "semantic_heavy"
    assert classify_retrieval_profile(5, 3) == "balanced"


def test_should_run_refinement_for_amended_query():
    from orchestrator.refinement_loop import should_run_refinement
    from orchestrator.schemas import Intent

    assert should_run_refinement(Intent.LAW_LOOKUP, "Has law 18 been amended?", "heavy")


def test_should_not_run_refinement_for_light_guide():
    from orchestrator.refinement_loop import should_run_refinement
    from orchestrator.schemas import Intent

    assert not should_run_refinement(Intent.FAQ, "register a company", "light")


def test_refinement_limits_legal_analysis():
    from orchestrator.refinement_loop import refinement_limits
    from orchestrator.schemas import Intent

    rounds, budget = refinement_limits(Intent.LEGAL_ANALYSIS, "heavy", "analysis")
    assert rounds >= 3
    assert budget >= 45000


def test_doc_ids_from_hits():
    from orchestrator.refinement_loop import _doc_ids_from_hits

    hits = [{"payload": {"document_id": "SYR_LAW_1"}}]
    assert _doc_ids_from_hits(hits) == {"SYR_LAW_1"}


def test_refinement_stops_on_confidence_improved():
    from unittest.mock import MagicMock, patch

    from orchestrator.planner import Plan
    from orchestrator.refinement_loop import run_refinement_loop
    from orchestrator.schemas import Intent, OrchestratorRequest

    req = OrchestratorRequest(query="amended labor law")
    plan = Plan(intent=Intent.LEGAL_ANALYSIS, query=req.query, plan_profile="heavy")
    trace = MagicMock()
    trace.summary.return_value = {"total_ms": 100}

    intermediate = [{"step_id": 1}]
    output = {"sections": [{"body": "x"}], "global_law_refs": [{"law_id": "L1"}]}

    call_count = {"n": 0}

    def fake_execute(p, trace=None):
        call_count["n"] += 1
        return intermediate, output

    with patch("orchestrator.refinement_loop.rag_search_fn", return_value=[{"payload": {"document_id": "NEW"}, "score": 0.6}]):
        with patch("orchestrator.refinement_loop.build_plan", return_value=plan):
            with patch("orchestrator.refinement_loop.compute_confidence", side_effect=["low", "medium"]):
                with patch("orchestrator.refinement_loop.validate_final_output", return_value=output):
                    _, _, _, records = run_refinement_loop(
                        req,
                        Intent.LEGAL_ANALYSIS,
                        plan,
                        trace,
                        list(intermediate),
                        dict(output),
                        refine_query_fn=lambda q, i, profile="balanced": q + " refined",
                        normalise_fn=lambda x: x,
                        execute_plan_fn=fake_execute,
                        corpus=MagicMock(),
                    )

    assert call_count["n"] >= 1
    assert any(r.get("step") == "refinement_round" for r in records)


def test_refinement_skips_for_non_eligible_intent():
    from unittest.mock import MagicMock

    from orchestrator.planner import Plan
    from orchestrator.refinement_loop import run_refinement_loop
    from orchestrator.schemas import Intent, OrchestratorRequest

    req = OrchestratorRequest(query="hello")
    plan = Plan(intent=Intent.FAQ, query=req.query, plan_profile="light")
    trace = MagicMock()
    trace.summary.return_value = {"total_ms": 0}
    _, _, _, records = run_refinement_loop(
        req,
        Intent.FAQ,
        plan,
        trace,
        [],
        {},
        refine_query_fn=lambda q, i, profile="balanced": q,
        normalise_fn=lambda x: x,
        execute_plan_fn=MagicMock(),
        corpus=MagicMock(),
    )
    assert records == []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-labels", action="store_true")
    parser.add_argument("--live", action="store_true", help="Call live hybrid_search (requires stack)")
    parser.add_argument("--sweep-k", action="store_true", help="Sweep HYBRID_RRF_K offline")
    parser.add_argument("--check-baseline", action="store_true")
    parser.add_argument("--write-baseline", action="store_true", help="Write eval report to baseline JSON")
    args = parser.parse_args()

    if args.eval_labels:
        report = run_eval_labels(live=args.live, sweep_k=args.sweep_k)
        if args.write_baseline and not args.sweep_k:
            write_baseline(report, live=args.live)
        if args.check_baseline and not args.sweep_k:
            if report.get("graph_failures"):
                return 1
            return check_baseline(report, live=args.live)
        return 0

    try:
        test_rrf_merges_distinct_lists()
        test_rrf_boosts_overlap()
        test_acl_forbidden_doc_not_in_fusion()
        test_classify_retrieval_profile()
        test_should_run_refinement_for_amended_query()
        test_should_not_run_refinement_for_light_guide()
        test_refinement_limits_legal_analysis()
        test_doc_ids_from_hits()
        test_refinement_stops_on_confidence_improved()
        test_refinement_skips_for_non_eligible_intent()
    except ModuleNotFoundError as e:
        print(f"SKIP orchestrator tests (missing deps): {e}", file=sys.stderr)
        test_rrf_merges_distinct_lists()
        test_rrf_boosts_overlap()
        test_acl_forbidden_doc_not_in_fusion()
        test_classify_retrieval_profile()
    print("OK: test_refinement_hybrid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
