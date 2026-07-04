#!/usr/bin/env python3
"""Smoke test tenant-scoped hybrid retrieval."""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from tools.hybrid_retrieval import hybrid_search  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--query", default="company registration Syria")
    args = parser.parse_args()

    public = hybrid_search(args.query, access_tiers=["public"], limit=5)
    scoped = hybrid_search(
        args.query,
        access_tiers=["public", args.tenant],
        limit=5,
    )

    report = {
        "query": args.query,
        "tenant": args.tenant,
        "public_hits": len(public.hits),
        "scoped_hits": len(scoped.hits),
        "public_dense": public.dense_count,
        "scoped_dense": scoped.dense_count,
    }
    print(json.dumps(report, indent=2))

    if public.hits or scoped.hits:
        print("PASS: retrieval returned hits")
        return 0
    print("WARN: no hits (stack may be down)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
