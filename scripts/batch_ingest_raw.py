#!/usr/bin/env python3
"""Rebuild the national law corpus from local parliament PDFs and Marsoum text.

Requires system `pdftotext` (poppler). Writes a temp SQLite file, verifies it,
then replaces `data/national_law_service.sqlite`. If that file exists, the new
version keeps its event log and adds one event for each law that changed, so
installations accept the next release as an update. Demo fixtures stay in
`data/demo_law_service.sqlite`.

Usage:
  python scripts/batch_ingest_raw.py --sqlite-db data/national_law_service.sqlite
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

from law_service.ingest.extract import MissingPdfToTextError, MissingPypdfError  # noqa: E402
from law_service.ingest.pipeline import rebuild_canonical_corpus  # noqa: E402

_LOSSES_SHOWN = 20


def _print_history(history: dict[str, Any]) -> None:
    """Tell the operator what this version adds to the event log."""
    if not history:
        return
    print(f"Event log: {history['base_tip_seq']} -> {history['tip_seq']} events", file=sys.stderr)
    for name in ("added", "corrected", "withdrawn"):
        print(f"  laws {name}: {len(history[name])}", file=sys.stderr)
    if history["names_changed"]:
        print("  the lookup table of names was rebuilt", file=sys.stderr)
    notes = {
        "held_back": "Left as they are, because they rest on a person's change",
        "links_left_out": "Links left out, because they would make a circle",
    }
    for name, note in notes.items():
        if history[name]:
            print(f"  {note}: {', '.join(history[name])}", file=sys.stderr)


def _print_content_review(review: dict[str, Any]) -> None:
    """Tell the operator which laws to read before this version is accepted."""
    gaps = review.get("article_number_gaps", [])
    losses = review.get("smaller_than_before", [])
    print(f"Laws with missing article numbers: {len(gaps)}", file=sys.stderr)
    print(f"Laws smaller than in the previous version: {len(losses)}", file=sys.stderr)
    for loss in losses[:_LOSSES_SHOWN]:
        print(
            f"  {loss['law_id']}: articles {loss['articles_before']} -> {loss['articles_now']}, "
            f"words {loss['words_before']} -> {loss['words_now']}",
            file=sys.stderr,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the real national law corpus.")
    parser.add_argument(
        "--sqlite-db",
        default="data/national_law_service.sqlite",
        help="Canonical SQLite DB path for real laws",
    )
    parser.add_argument("--postgres-url", default="", help="Optional Postgres URL")
    parser.add_argument(
        "--laws-dir",
        default="data/raw/syrian_law_1920-2024_ar",
        help="Directory of raw Syrian parliament PDFs",
    )
    parser.add_argument(
        "--html-dir",
        default="data/raw/parlimant_laws_html",
        help="Directory of the saved parliament HTML pages, the first choice for law text",
    )
    parser.add_argument(
        "--marsoum-dir",
        default="data/raw/syrian_memory_marsoum",
        help="Directory of raw Marsoums",
    )
    parser.add_argument("--limit", type=int, default=0, help="Optional max laws to ingest (0 = all)")
    parser.add_argument(
        "--report",
        default="data/seed_logs/ingest_report.json",
        help="Ingest report path",
    )
    parser.add_argument(
        "--no-replace",
        action="store_true",
        help="Write the temp rebuild DB without replacing the canonical file",
    )
    parser.add_argument(
        "--accept-losses",
        action="store_true",
        help="Replace the canonical file even if a law is gone or lost most of its text",
    )
    args = parser.parse_args(argv)

    try:
        report = rebuild_canonical_corpus(
            sqlite_db=Path(args.sqlite_db),
            laws_dir=Path(args.laws_dir),
            marsoum_dir=Path(args.marsoum_dir),
            html_dir=Path(args.html_dir),
            report_path=Path(args.report),
            postgres_url=args.postgres_url,
            limit=args.limit,
            replace_canonical=not args.no_replace and not args.postgres_url,
            accept_losses=args.accept_losses,
        )
    except (MissingPdfToTextError, MissingPypdfError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Corpus rebuild failed: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    _print_history(report.history)
    _print_content_review(report.content_review)
    if report.enact_errors:
        return 1
    if args.limit <= 0 and not args.postgres_url and not report.verification.get("ok", False):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
