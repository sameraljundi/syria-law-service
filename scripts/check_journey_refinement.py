#!/usr/bin/env python3
"""CI checks for refinement_round usage by journey category."""
from __future__ import annotations

import json
import sys
from pathlib import Path

GRAPH_TOOLS = {"get_article_by_id", "get_amendment_chain", "check_law_status"}


def _has_graph_tool(journey: dict) -> bool:
    for step in journey.get("executed_steps") or []:
        if (step or {}).get("tool") in GRAPH_TOOLS:
            return True
    return False


def _has_graph_facts(journey: dict) -> bool:
    facts = journey.get("graph_facts") or []
    if not facts:
        return False
    return any(
        isinstance(f, dict) and (f.get("status") is not None or f.get("in_force") is not None)
        for f in facts
    )


def main() -> int:
    report_path = Path(sys.argv[1] if len(sys.argv) > 1 else "test_results.json")
    if not report_path.is_file():
        print(f"FAIL: {report_path} not found", file=sys.stderr)
        return 1

    data = json.loads(report_path.read_text(encoding="utf-8"))
    failures: list[str] = []

    for item in data.get("results", []):
        category = item.get("category") or item.get("journey", {}).get("category") or ""
        journey = item.get("journey") or {}
        rounds = journey.get("refinement_rounds") or []
        n_rounds = len(rounds)

        if "CAT 7" in category or "Amended" in category:
            has_graph = _has_graph_tool(journey)
            has_facts = _has_graph_facts(journey)
            if not has_graph and not has_facts:
                failures.append(
                    f"CAT7 {item.get('query', '')[:50]}: expected graph tool or graph_facts"
                )

        if "Business Guides" in category and n_rounds > 1:
            failures.append(f"Guide {item.get('query', '')[:50]}: refinement_rounds={n_rounds} > 1")

        if "CAT 9" in category and n_rounds > 0:
            failures.append(f"Edge {item.get('query', '')[:50]}: unexpected refinement rounds")

    if failures:
        for f in failures:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1

    print("PASS: refinement journey rules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
