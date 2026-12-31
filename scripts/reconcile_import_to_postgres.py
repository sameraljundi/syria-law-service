#!/usr/bin/env python3
"""Delta Reconciliation Importer: compute non-destructive deltas between a new import SQLite DB
and an existing target database (SQLite or Postgres) without losing human edits or resetting
`ledger_tip_seq`.

Usage:
  python scripts/reconcile_import_to_postgres.py \
      --incoming data/import_8.sqlite \
      --base data/national_law_service.sqlite \
      --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.ingest.record_changes import find_changes, read_corpus  # noqa: E402


def compute_delta_report(base_db: Path, incoming_db: Path, *, actor_id: str = "batch-ingest") -> dict[str, Any]:
    """Compute a dry-run delta summary comparing `incoming_db` against `base_db`."""
    base = read_corpus(base_db)
    incoming = read_corpus(incoming_db)
    changes = find_changes(base, incoming)
    human_edited = {ev.law_id for ev in base.events if ev.actor_id != actor_id}

    to_add: list[str] = []
    to_correct: list[str] = []
    to_withdraw: list[str] = []
    held_back: list[str] = []

    for ch in changes:
        if ch.law_id in human_edited:
            held_back.append(ch.law_id)
            continue
        if ch.before is None and ch.after is not None:
            to_add.append(ch.law_id)
        elif ch.after is None:
            to_withdraw.append(ch.law_id)
        else:
            to_correct.append(ch.law_id)

    return {
        "base_tip_seq": base.events[-1].seq if base.events else 0,
        "added": sorted(to_add),
        "corrected": sorted(to_correct),
        "withdrawn": sorted(to_withdraw),
        "held_back_human_edited": sorted(held_back),
        "total_deltas": len(to_add) + len(to_correct) + len(to_withdraw),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Accepted base SQLite database")
    parser.add_argument("--incoming", required=True, help="New batch-import SQLite database")
    parser.add_argument("--actor-id", default="batch-ingest")
    parser.add_argument("--dry-run", action="store_true", help="Print delta report without writing")
    args = parser.parse_args(argv)

    report = compute_delta_report(Path(args.base), Path(args.incoming), actor_id=args.actor_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
