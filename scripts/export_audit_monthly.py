#!/usr/bin/env python3
"""Export query_audit, query_misses, and query_feedback for a date range."""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime
from pathlib import Path

import psycopg2
import psycopg2.extras

POSTGRES_URL = os.getenv(
    "POSTGRES_URL",
    "postgresql://postgres:securepassword123@localhost:5432/sovereign_legal_db",
)


def _fetch(conn, table: str, date_from: str, date_to: str) -> list[dict]:
    sql = f"""
        SELECT * FROM {table}
        WHERE created_at >= %s::date AND created_at < (%s::date + interval '1 day')
        ORDER BY created_at
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, (date_from, date_to))
        return [dict(r) for r in cur.fetchall()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Export audit tables by date range")
    parser.add_argument("--from", dest="date_from", required=True, help="YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", required=True, help="YYYY-MM-DD")
    parser.add_argument("--format", choices=("csv", "json"), default="json")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    conn = psycopg2.connect(POSTGRES_URL)
    payload = {
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "range": {"from": args.date_from, "to": args.date_to},
        "query_audit": _fetch(conn, "query_audit", args.date_from, args.date_to),
        "query_misses": _fetch(conn, "query_misses", args.date_from, args.date_to),
        "query_feedback": _fetch(conn, "query_feedback", args.date_from, args.date_to),
    }
    conn.close()

    out = args.out or Path("exports") / f"audit_{args.date_from}_{args.date_to}.{args.format}"
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.format == "json":
        out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    else:
        with out.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            for table, rows in payload.items():
                if not isinstance(rows, list) or not rows:
                    continue
                writer.writerow([f"## {table}"])
                writer.writerow(list(rows[0].keys()))
                for row in rows:
                    writer.writerow([row.get(k) for k in rows[0].keys()])
                writer.writerow([])

    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
