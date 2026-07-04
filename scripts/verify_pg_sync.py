#!/usr/bin/env python3
"""Verify Postgres laws table row count after sync_laws_to_pg."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg2

POSTGRES_URL = os.getenv(
    "POSTGRES_URL",
    "postgresql://postgres:securepassword123@postgres:5432/sovereign_legal_db",
)
MANIFEST = Path(os.getenv("LEGISLATION_MANIFEST", "data/legislation_master.json"))
MIN_EXPECTED = int(os.getenv("PG_SYNC_MIN_ROWS", "100"))


def main() -> int:
    expected = MIN_EXPECTED
    if MANIFEST.is_file():
        try:
            stats = json.loads(MANIFEST.read_text(encoding="utf-8")).get("_schema", {}).get("stats", {})
            expected = max(MIN_EXPECTED, int(stats.get("total_documents", MIN_EXPECTED)))
        except Exception:
            pass

    conn = psycopg2.connect(POSTGRES_URL)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM laws;")
    count = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM laws WHERE canonical_id IS NOT NULL;")
    with_cid = cur.fetchone()[0]
    cur.close()
    conn.close()

    print(json.dumps({"laws_count": count, "with_canonical_id": with_cid, "expected_min": expected}, indent=2))
    if count < MIN_EXPECTED:
        print(f"FAIL: laws count {count} < minimum {MIN_EXPECTED}", file=sys.stderr)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
