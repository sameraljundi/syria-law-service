#!/usr/bin/env python3
"""Analyze test_results.json for refinement rounds that did not improve answers (Sprint C)."""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS = ROOT / "test_results.json"


def analyze(path: Path) -> Dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    journeys = data.get("journeys") or data.get("results") or data.get("cases") or []
    if isinstance(data, list):
        journeys = data

    by_intent: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    wasteful = 0
    total_with_refine = 0

    for row in journeys:
        if not isinstance(row, dict):
            continue
        intent = str(row.get("intent") or row.get("expected_intent") or "unknown")
        rounds = int(row.get("refinement_rounds") or 0)
        if rounds <= 0:
            # try intermediate
            for step in row.get("intermediate") or row.get("steps") or []:
                if isinstance(step, dict) and step.get("step") == "refinement_round":
                    rounds += 1
        if rounds <= 0:
            continue
        total_with_refine += 1
        conf_before = row.get("confidence_before") or row.get("confidence")
        conf_after = row.get("confidence_after") or row.get("confidence")
        answer_before = row.get("answer_before") or ""
        answer_after = row.get("answer_after") or row.get("answer") or ""
        unchanged = (
            (conf_before and conf_after and conf_before == conf_after)
            or (answer_before and answer_after and answer_before.strip() == answer_after.strip())
            or row.get("refinement_no_change")
        )
        if unchanged:
            wasteful += 1
        by_intent[intent].append({"rounds": rounds, "wasteful": bool(unchanged), "id": row.get("id")})

    report = {
        "source": str(path),
        "queries_with_refinement": total_with_refine,
        "wasteful_refinement": wasteful,
        "wasteful_rate": round(wasteful / max(total_with_refine, 1), 4),
        "by_intent": {
            intent: {
                "count": len(rows),
                "wasteful": sum(1 for r in rows if r["wasteful"]),
                "avg_rounds": round(sum(r["rounds"] for r in rows) / max(len(rows), 1), 2),
            }
            for intent, rows in sorted(by_intent.items())
        },
        "recommendation": (
            "Tighten refinement_policies.yaml max_rounds or raise min_confidence_exit "
            "for intents with high wasteful_rate."
            if wasteful
            else "No wasteful refinement detected in this file."
        ),
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    args = parser.parse_args()
    if not args.results.is_file():
        print(json.dumps({"error": f"missing {args.results}", "queries_with_refinement": 0}))
        return 0
    report = analyze(args.results)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
