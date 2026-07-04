#!/usr/bin/env python3
"""Validate Playwright journey captures and write frontend_test_results.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "backend"))

from journey_validation import (
    ORCHESTRATOR,
    QDRANT,
    TIMEOUT,
    Result,
    TestCase,
    build_journey_trace,
    journey_assert_to_response,
    validate_orchestrator_response,
    validate_ui_dom,
    write_report,
)


def load_captures(captures_dir: Path) -> list[dict]:
    if not captures_dir.is_dir():
        return []
    files = sorted(captures_dir.glob("*.json"))
    out: list[dict] = []
    for f in files:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError as e:
            print(f"WARN: skip {f}: {e}", file=sys.stderr)
    return out


def process_capture(capture: dict) -> tuple[TestCase, Result]:
    case_meta = capture.get("case") or {}
    case = TestCase(
        category=case_meta.get("category", ""),
        name=case_meta.get("name", ""),
        query=case_meta.get("query", capture.get("query", "")),
        kwargs={
            k: case_meta[k]
            for k in (
                "session",
                "expect_intent",
                "expect_no_answer",
                "expect_retrieval_id",
                "expect_graph_tool",
                "expect_graph_facts",
            )
            if k in case_meta
        },
    )
    kwargs = dict(case.kwargs)
    session = kwargs.pop("session", "test-auto")

    http_status = capture.get("http_status", 200)
    dom = capture.get("dom") or {}
    sse_events = capture.get("sse_events") or []
    journey_assert = capture.get("journey_assert") or {}

    content = dom.get("answer_text") or ""
    for ev in reversed(sse_events):
        if isinstance(ev, dict) and ev.get("content"):
            content = ev["content"]
            break

    if capture.get("system_error") or dom.get("system_error"):
        r = Result(query=case.query)
        err = capture.get("system_error") or dom.get("system_error")
        r.failed.append(f"browser error: {err}")
        r.journey = build_journey_trace(
            case=case,
            session=session,
            response=None,
            http_status=http_status,
            elapsed_ms=capture.get("elapsed_ms", 0),
            error=err,
            path="browser",
        )
        r.journey["ui"] = dom
        r.journey["sse_event_count"] = len(sse_events)
        return case, r

    if journey_assert:
        response = journey_assert_to_response(journey_assert, content=content)
    else:
        response = {
            "intent": None,
            "safe_output": {"sections": [{"body": content}] if content else []},
            "intermediate": [],
        }

    r = validate_orchestrator_response(
        response,
        expect_intent=kwargs.get("expect_intent"),
        expect_no_answer=kwargs.get("expect_no_answer", False),
        expect_retrieval_id=kwargs.get("expect_retrieval_id"),
        expect_graph_tool=kwargs.get("expect_graph_tool", False),
        expect_graph_facts=kwargs.get("expect_graph_facts", False),
        http_status=http_status if http_status else 200,
    )
    r.query = case.query

    sse_had_extraction = any(
        isinstance(e, dict) and e.get("extraction") for e in sse_events
    )
    sse_had_sources = any(
        isinstance(e, dict) and e.get("sources") for e in sse_events
    )
    ui_passed, ui_failed = validate_ui_dom(
        dom,
        lang=case_meta.get("lang", "en"),
        sse_had_extraction=sse_had_extraction,
        sse_had_sources=sse_had_sources,
    )
    r.passed.extend(ui_passed)
    r.failed.extend(ui_failed)

    r.journey = build_journey_trace(
        case=case,
        session=session,
        response=response,
        http_status=http_status,
        elapsed_ms=capture.get("elapsed_ms", 0),
        path="browser",
    )
    r.journey["ui"] = dom
    r.journey["sse_event_count"] = len(sse_events)
    return case, r


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate frontend journey captures")
    parser.add_argument(
        "captures",
        type=Path,
        nargs="?",
        default=ROOT / "frontend" / "e2e" / "captures",
        help="Directory of per-case capture JSON files",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=ROOT / "frontend_test_results.json",
    )
    args = parser.parse_args()

    captures = load_captures(args.captures)
    if not captures:
        print(f"FAIL: no captures in {args.captures}", file=sys.stderr)
        return 1

    paired: list[tuple[TestCase, Result]] = [process_capture(c) for c in captures]
    write_report(paired, args.output, path_label="browser")
    passed = sum(1 for _, r in paired if r.ok())
    total = len(paired)
    print(f"Frontend journey: {passed}/{total} passed → {args.output}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
