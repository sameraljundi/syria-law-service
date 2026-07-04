#!/usr/bin/env python3
"""
Syrian Legal AI — Automated Orchestration & Routing Test Suite (API path)

Run full suite:
  python3 tests/test_query_journey.py

Rerun only failures from last report:
  python3 tests/test_query_journey.py --failed-only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from journey_validation import (
    ARCHITECTURE_PIPELINE,
    ORCHESTRATOR,
    QDRANT,
    TIMEOUT,
    Result,
    TestCase,
    build_journey_trace,
    build_test_cases,
    validate_orchestrator_response,
    write_report,
)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "backend"))

DEFAULT_REPORT = ROOT / "test_results.json"

G = "\033[92m"
R = "\033[91m"
Y = "\033[93m"
B = "\033[94m"
RESET = "\033[0m"


def ok(s: str) -> str:
    return f"{G}✓ {s}{RESET}"


def fail(s: str) -> str:
    return f"{R}✗ {s}{RESET}"


def warn(s: str) -> str:
    return f"{Y}⚠ {s}{RESET}"


def hdr(s: str) -> str:
    return f"\n{B}{'─' * 60}\n  {s}\n{'─' * 60}{RESET}"


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= c <= "\u06FF" for c in text)


def _truncate_query(query: str, max_len: int = 70) -> str:
    return query if len(query) <= max_len else query[:max_len] + "…"


def _failed_case_label(r: Result) -> str:
    name = (r.journey or {}).get("test_name")
    if name:
        return f"[{name}]"
    if _has_arabic(r.query):
        return "[arabic query — see test_results.json]"
    return _truncate_query(r.query)


def _print_case_line(case: TestCase) -> None:
    q = _truncate_query(case.query)
    print(f"  {'→':>2} [{case.name}]")
    if _has_arabic(case.query):
        print(f"\u200F{q}")
    elif q:
        print(f"      {q}")


def log_query_journey() -> None:
    print(hdr("QUERY JOURNEY (architecture map)"))
    for pt in ARCHITECTURE_PIPELINE:
        api = f" → {pt['api']}" if pt.get("api") else ""
        print(f"  {pt['order']}. [{pt['stage']}] {pt['file']}::{pt['procedure']}{api}")


def query(
    case: TestCase,
    session: str = "test-auto",
    expect_intent: Optional[str] = None,
    expect_no_answer: bool = False,
    expect_retrieval_id: Optional[str] = None,
    expect_graph_tool: bool = False,
    expect_graph_facts: bool = False,
    persona: Optional[str] = None,
) -> Result:
    t0 = time.perf_counter()
    http_status: Optional[int] = None
    response: dict[str, Any] = {}
    err: Optional[str] = None

    try:
        resp = httpx.post(
            f"{ORCHESTRATOR}/query",
            json={
                "query": case.query,
                "session_id": session,
                **({"persona": persona} if persona else {}),
            },
            timeout=TIMEOUT,
        )
        http_status = resp.status_code
        parsed = resp.json()
        response = parsed if isinstance(parsed, dict) else {}

        if http_status != 200:
            r = Result(query=case.query, raw=response)
            r.failed.append(f"HTTP {http_status}")
            r.journey = build_journey_trace(
                case=case,
                session=session,
                response=response,
                http_status=http_status,
                elapsed_ms=(time.perf_counter() - t0) * 1000,
                error=f"HTTP {http_status}",
                path="api",
            )
            return r

        r = validate_orchestrator_response(
            response,
            expect_intent=expect_intent,
            expect_no_answer=expect_no_answer,
            expect_retrieval_id=expect_retrieval_id,
            expect_graph_tool=expect_graph_tool,
            expect_graph_facts=expect_graph_facts,
            http_status=http_status,
        )
        r.query = case.query
        r.raw = response

    except httpx.TimeoutException:
        err = f"TIMEOUT after {TIMEOUT}s"
        r = Result(query=case.query)
        r.failed.append(err)
    except Exception as e:
        err = f"EXCEPTION: {e}"
        r = Result(query=case.query)
        r.failed.append(err)

    elapsed_ms = (time.perf_counter() - t0) * 1000
    r.journey = build_journey_trace(
        case=case,
        session=session,
        response=response,
        http_status=http_status,
        elapsed_ms=elapsed_ms,
        error=err,
        path="api",
    )
    return r


def run_case(case: TestCase) -> Result:
    kwargs = dict(case.kwargs)
    sleep_before = kwargs.pop("sleep_before", 0)
    session = kwargs.pop("session", "test-auto")
    persona = kwargs.pop("persona", None)
    if sleep_before:
        time.sleep(sleep_before)
    _print_case_line(case)
    r = query(case, session=session, persona=persona, **kwargs)
    status = ok("PASS") if r.ok() else fail("FAIL")
    steps_n = len(r.journey.get("executed_steps", []))
    print(
        f"     {status}  score={r.score:.0%}  steps={steps_n}  "
        f"{r.journey.get('client_response', {}).get('elapsed_ms', 0):.0f}ms  "
        + "  ".join(r.passed[:2])
        + ("  " + "  ".join(warn(w) for w in r.warnings) if r.warnings else "")
        + ("  " + "  ".join(fail(f) for f in r.failed) if r.failed else "")
    )
    return r


def load_failed_queries(report_path: Path) -> set[str]:
    if not report_path.is_file():
        return set()
    data = json.loads(report_path.read_text(encoding="utf-8"))
    return {item["query"] for item in data.get("results", []) if not item.get("ok")}


def check_infra(label: str, url: str) -> bool:
    try:
        r = httpx.get(url, timeout=10)
        if r.status_code == 200:
            d = r.json()
            print(f"  {ok(label)}: {json.dumps(d)[:120]}")
            return True
        print(f"  {fail(label)}: HTTP {r.status_code}")
        return False
    except Exception as e:
        print(f"  {fail(label)}: {e}")
        return False


def print_summary(results: list[Result]) -> None:
    print(hdr("SUMMARY"))
    total = len(results)
    passed = sum(1 for r in results if r.ok())
    failed = total - passed
    avg = sum(r.score for r in results) / max(total, 1)

    print(f"  Total queries : {total}")
    print(f"  {ok(f'Passed : {passed}')}")
    if failed:
        print(f"  {fail(f'Failed : {failed}')}")
        print("\n  Failed queries:")
        for r in results:
            if not r.ok():
                print(f"    {fail(_failed_case_label(r))}")
                for item in r.failed:
                    print(f"      → {item}")
    print(f"  Avg score     : {avg:.0%}")
    print(f"  Timeout       : {TIMEOUT}s")
    print(f"  Journey logs  : per-query 'journey' in test_results.json")


def main() -> int:
    parser = argparse.ArgumentParser(description="Syrian Legal AI query journey tests (API)")
    parser.add_argument("--failed-only", action="store_true")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--infra", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    all_cases = build_test_cases()
    if args.failed_only:
        failed_queries = load_failed_queries(args.report)
        cases = [c for c in all_cases if c.query in failed_queries]
        if not cases:
            print(f"No failed queries found in {args.report}")
            return 1
        print(hdr(f"RERUN FAILED ONLY ({len(cases)} queries, timeout={TIMEOUT}s)"))
    else:
        cases = all_cases

    if args.limit and args.limit > 0:
        cases = cases[: args.limit]

    log_query_journey()

    paired_results: list[tuple[TestCase, Result]] = []
    current_category = None
    for case in cases:
        if case.category != current_category:
            current_category = case.category
            print(hdr(current_category))
        paired_results.append((case, run_case(case)))

    if args.infra or not args.failed_only:
        print(hdr("CAT 10 — Infrastructure"))
        check_infra("orchestrator /health", f"{ORCHESTRATOR}/health")
        check_infra("qdrant sovereign_legal_nodes", f"{QDRANT}/collections/sovereign_legal_nodes")
        check_infra("qdrant business_guides", f"{QDRANT}/collections/business_guides")

    flat_results = [r for _, r in paired_results]
    print_summary(flat_results)
    write_report(
        paired_results,
        args.report,
        merge_from=args.report if args.failed_only else None,
        path_label="api",
    )
    print(f"\n  Report saved → {args.report}")
    return 0 if all(r.ok() for r in flat_results) else 1


if __name__ == "__main__":
    sys.exit(main())
