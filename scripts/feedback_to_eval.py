#!/usr/bin/env python3
"""Sample thumbs-down feedback into agent-eval / retrieval label candidates (Sprint F).

Reads query_feedback (reason=wrong_law|incomplete) and writes a weekly sample
to tests/fixtures/feedback_eval_candidates.json for human curation.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "feedback_eval_candidates.json"

sys.path.insert(0, str(ROOT / "backend"))


def fetch_negative_feedback(limit: int = 50) -> List[Dict[str, Any]]:
    from orchestrator.db import db_conn

    rows: List[Dict[str, Any]] = []
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT correlation_id, rating, comment, reason, query_text, created_at
                FROM query_feedback
                WHERE rating = -1
                  AND (reason IN ('wrong_law', 'incomplete') OR reason IS NULL)
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            cols = [d[0] for d in cur.description]
            for row in cur.fetchall():
                rows.append(dict(zip(cols, row)))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        rows = fetch_negative_feedback(args.limit)
    except Exception as e:
        print(json.dumps({"error": str(e), "candidates": []}))
        return 0

    candidates = []
    for r in rows:
        qt = r.get("query_text") or ""
        if not qt:
            continue
        candidates.append({
            "query": qt,
            "reason": r.get("reason") or "unspecified",
            "comment": r.get("comment"),
            "correlation_id": r.get("correlation_id"),
            "suggested_query_class": None,
            "expected_doc_ids": [],
            "needs_curation": True,
        })

    payload = {
        "description": "Auto-sampled from query_feedback for weekly label curation",
        "count": len(candidates),
        "candidates": candidates,
    }
    if not args.dry_run:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        print(f"Wrote {len(candidates)} candidates to {OUT}")
    else:
        print(json.dumps(payload, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
