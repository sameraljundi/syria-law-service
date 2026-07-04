#!/usr/bin/env python3
"""Suggest query_aliases additions from failed journey tests and low-confidence audit."""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "test_results.json"
OUT = ROOT / "data" / "alias_suggestions.csv"


def main() -> int:
    rows: list[tuple[str, str, str]] = []
    if RESULTS.is_file():
        data = json.loads(RESULTS.read_text(encoding="utf-8"))
        for journey in data.get("journeys") or []:
            if journey.get("failed"):
                rows.append((
                    journey.get("test_name", ""),
                    journey.get("client_request", {}).get("body", {}).get("query", ""),
                    "journey_fail",
                ))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source", "query", "reason"])
        for r in rows:
            w.writerow(r)

    print(f"Wrote {len(rows)} suggestion(s) to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
