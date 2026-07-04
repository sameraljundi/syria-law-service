#!/usr/bin/env python3
"""Fail CI when journey pass rate < 100% or p95 latency regresses >20% vs baseline."""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "test_results.json")
BASELINE = ROOT / "tests" / "baselines" / "p95_latency.json"
REGRESSION_FACTOR = float(__import__("os").getenv("P95_REGRESSION_FACTOR", "1.2"))
# Set P95_ENFORCE=0 on local/dev Ollama to gate on pass-rate only.
P95_ENFORCE = __import__("os").getenv("P95_ENFORCE", "1").lower() not in ("0", "false", "no")


def latency_bucket(category: str, test_name: str) -> str:
    cat = (category or "").lower()
    name = (test_name or "").lower()
    if "business guides" in cat:
        return "guides"
    if "tax" in name or "tax" in cat:
        return "tax_law"
    if any(k in cat for k in ("invest", "compliance", "cross-domain")):
        return "investment_compliance"
    return "default"


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = max(0, min(len(xs) - 1, math.ceil(0.95 * len(xs)) - 1))
    return xs[idx]


def main() -> int:
    if not REPORT.is_file():
        print(f"FAIL: report not found: {REPORT}", file=sys.stderr)
        return 1
    if not BASELINE.is_file():
        print(f"FAIL: baseline not found: {BASELINE}", file=sys.stderr)
        return 1

    report = json.loads(REPORT.read_text(encoding="utf-8"))
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    results = report.get("results", [])
    total = len(results)
    passed = sum(1 for r in results if r.get("ok"))
    failed = total - passed

    print(f"Journey pass rate: {passed}/{total}")
    if failed:
        print(f"FAIL: {failed} journey case(s) failed", file=sys.stderr)
        return 1

    if not P95_ENFORCE:
        print("SKIP: p95 latency gate disabled (P95_ENFORCE=0)")
        print("PASS: journey gate (correctness only)")
        return 0

    by_bucket: dict[str, list[float]] = defaultdict(list)
    for row in results:
        journey = row.get("journey") or {}
        elapsed = (journey.get("client_response") or {}).get("elapsed_ms")
        if elapsed is None:
            continue
        bucket = latency_bucket(row.get("category", ""), row.get("test_name", ""))
        by_bucket[bucket].append(float(elapsed))

    ok = True
    for bucket, latencies in sorted(by_bucket.items()):
        observed = p95(latencies)
        limit = float((baseline.get(bucket) or baseline.get("default", {})).get("p95_ms", 25000))
        allowed = limit * REGRESSION_FACTOR
        status = "PASS" if observed <= allowed else "FAIL"
        print(f"  p95 {bucket}: {observed:.0f}ms (limit {allowed:.0f}ms) {status}")
        if observed > allowed:
            ok = False

    if not ok:
        print("FAIL: p95 latency regression", file=sys.stderr)
        return 1
    print("PASS: journey gate")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
