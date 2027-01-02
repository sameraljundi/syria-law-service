#!/usr/bin/env python3
"""Collect new Jard presidential/legislative decrees into a review queue.

Does not enact anything unless `--approve` is passed for a reviewed queue file.
Uses Jard MCP when `JARD_API_KEY` is set; otherwise falls back to public
decision pages listed in the Jard sitemap.

Usage:
  python scripts/fetch_jard_updates.py --sqlite-db data/national_law_service.sqlite
  python scripts/fetch_jard_updates.py --approve data/pending_review/jard/presidential-decree-248-2026.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.ingest.jard import (  # noqa: E402
    approve_and_enact,
    collect_jard_candidates,
    default_api_key,
)


def _existing_ids(db_path: Path) -> set[str]:
    if not db_path.is_file():
        return set()
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0] for row in conn.execute("SELECT id FROM laws")}
    finally:
        conn.close()


def _latest_decree_date(db_path: Path) -> date | None:
    if not db_path.is_file():
        return None
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            """
            SELECT MAX(entry_into_force_date)
            FROM laws
            WHERE id LIKE 'PRES-DEC-%' OR id LIKE 'LEG-DECREE-%'
            """
        ).fetchone()
        if row and row[0]:
            return date.fromisoformat(row[0])
        return None
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reviewed Jard decree update feed.")
    parser.add_argument("--sqlite-db", default="data/national_law_service.sqlite")
    parser.add_argument("--queue-dir", default="data/pending_review/jard")
    parser.add_argument(
        "--approve",
        default="",
        help="Path to a reviewed queue JSON file to enact after central review",
    )
    parser.add_argument(
        "--newer-than",
        default="",
        help="Optional YYYY-MM-DD cutoff; defaults to the latest ingested decree date",
    )
    parser.add_argument(
        "--reviewer",
        default="",
        help="Required human reviewer ID when approving a verified Gazette-matched item",
    )
    args = parser.parse_args(argv)

    db_path = Path(args.sqlite_db)
    if args.approve:
        if not args.reviewer.strip():
            print(
                "Refusing --approve without --reviewer: Jard posts require explicit human "
                "verification against the Official Gazette before enacting.",
                file=sys.stderr,
            )
            return 2
        result = approve_and_enact(
            queue_file=Path(args.approve),
            sqlite_db=db_path,
            reviewer=args.reviewer.strip(),
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    newer = date.fromisoformat(args.newer_than) if args.newer_than else _latest_decree_date(db_path)
    candidates = collect_jard_candidates(
        existing_ids=_existing_ids(db_path),
        queue_dir=Path(args.queue_dir),
        api_key=default_api_key(),
        newer_than=newer,
    )
    summary = {
        "queued": len(candidates),
        "queue_dir": args.queue_dir,
        "newer_than": newer.isoformat() if newer else None,
        "used_mcp": bool(default_api_key()),
        "ids": [c.law_id for c in candidates],
        "note": "Items stay in pending_review. Enact only with --approve after checking the original post.",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
