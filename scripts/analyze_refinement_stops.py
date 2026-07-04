#!/usr/bin/env python3
"""Summarize refinement stop reasons from test_results.json journey logs."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", nargs="?", default="test_results.json")
    parser.add_argument("--out", type=Path, default=Path("exports/refinement_stops.csv"))
    args = parser.parse_args()

    path = Path(args.report)
    if not path.is_file():
        print(f"FAIL: {path} not found", file=sys.stderr)
        return 1

    data = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    reason_counts: Counter = Counter()

    for item in data.get("results", []):
        journey = item.get("journey") or {}
        category = item.get("category") or journey.get("category") or ""
        graph_facts_count = len(journey.get("graph_facts") or [])
        journey_profile = journey.get("retrieval_profile")
        query = item.get("query", "")[:80]

        rounds = journey.get("refinement_rounds") or []
        if not rounds:
            reason_counts["no_refinement"] += 1
            rows.append({
                "query": query,
                "category": category,
                "round": "",
                "stop_reason": "no_refinement",
                "confidence": journey.get("confidence"),
                "retrieval_profile": journey_profile,
                "graph_facts_count": graph_facts_count,
            })
            continue

        for rnd in rounds:
            reason = rnd.get("stop_reason") or "unknown"
            reason_counts[reason] += 1
            rows.append({
                "query": query,
                "category": category,
                "round": rnd.get("round"),
                "stop_reason": reason,
                "confidence": rnd.get("confidence"),
                "retrieval_profile": rnd.get("retrieval_profile") or journey_profile,
                "dense_count": rnd.get("dense_count"),
                "sparse_count": rnd.get("sparse_count"),
                "graph_facts_count": graph_facts_count,
            })

    args.out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "query", "category", "round", "stop_reason", "confidence",
        "retrieval_profile", "dense_count", "sparse_count", "graph_facts_count",
    ]
    if rows:
        with args.out.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    print(json.dumps(dict(reason_counts), indent=2))
    print(f"Wrote {args.out} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
