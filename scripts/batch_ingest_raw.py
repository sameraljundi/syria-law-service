#!/usr/bin/env python3
"""Batch ingest raw Syrian laws (1920-2024) and Marsoums (2025+) into National Law Service.

Usage:
  uv run --no-project --python 3.12 --with pypdf python scripts/batch_ingest_raw.py \
      --sqlite-db data/national_law_service.sqlite
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from law_service.application import (  # noqa: E402
    DraftArticleInput,
    EnactLawCommand,
    LawCommandService,
)
from law_service.domain import (  # noqa: E402
    ClearanceLevel,
    ConsumerPrincipal,
    ConsumerTier,
    InstrumentType,
    LawStatus,
)
from law_service.infrastructure.persistence import (  # noqa: E402
    PostgresUnitOfWork,
    SqliteUnitOfWork,
    init_sqlite_database,
)

_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_FILENAME_META_RE = re.compile(
    r"(?P<kind>المرسوم\s+التشريعي|مرسوم\s+تشريعي|القانون|قانون|المرسوم|مرسوم)"
    r"\s*(?:رقم)?\s*(?P<num>\d{1,5})\s*(?:لعام|لسنة|/)\s*(?P<year>(?:19|20)\d{2})",
    re.I,
)
_PAGE_SUFFIX_RE = re.compile(r"_\d+$")


def _extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        chunks = [page.extract_text() or "" for page in reader.pages[:20]]
        return "\n".join(c.strip() for c in chunks if c and c.strip()).strip()
    except Exception:
        return ""


def _parse_file_entry(
    file_path: Path,
    *,
    source_tag: str,
) -> Optional[dict]:
    stem = _PAGE_SUFFIX_RE.sub("", file_path.stem).translate(_DIGIT_MAP)
    m = _FILENAME_META_RE.search(stem)
    if not m:
        return None

    kind_raw = m.group("kind")
    num = m.group("num")
    year = int(m.group("year"))

    if "التشريعي" in kind_raw or "تشريعي" in kind_raw:
        inst = InstrumentType.LEGISLATIVE_DECREE
        law_id = f"LEG-DECREE-{num}-{year}"
        law_number = f"Legislative Decree {num}/{year}"
        issuing_auth = "President of the Republic (Legislative)"
    elif "المرسوم" in kind_raw or "مرسوم" in kind_raw:
        inst = InstrumentType.PRESIDENTIAL_DECREE
        law_id = f"PRES-DEC-{num}-{year}"
        law_number = f"Presidential Decree {num}/{year}"
        issuing_auth = "President of the Republic"
    else:
        inst = InstrumentType.PARLIAMENTARY_LAW
        law_id = f"LAW-{num}-{year}"
        law_number = f"Law {num}/{year}"
        issuing_auth = "People's Assembly"

    # Infer month if parent folder is MM (e.g., 2025/05)
    month = 1
    if file_path.parent.name.isdigit() and 1 <= int(file_path.parent.name) <= 12:
        month = int(file_path.parent.name)

    title_ar = re.sub(r"^\d+_", "", stem).strip() or law_number
    return {
        "law_id": law_id,
        "law_number": law_number,
        "title_ar": title_ar[:500],
        "year": year,
        "instrument_type": inst,
        "issuing_authority": issuing_auth,
        "effective_from": date(year, month, 1),
        "file_path": file_path,
        "source_tag": source_tag,
    }


def _load_text_for_entry(entry: dict) -> str:
    p: Path = entry["file_path"]
    ext = p.suffix.lower()
    if ext == ".txt":
        try:
            txt = p.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                return txt[:20000]
        except Exception:
            pass
    elif ext == ".pdf":
        txt = _extract_pdf_text(p)
        if txt:
            return txt[:20000]
    return entry["title_ar"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Batch ingest raw laws and marsoums.")
    parser.add_argument(
        "--sqlite-db",
        default="data/national_law_service.sqlite",
        help="Target SQLite DB path",
    )
    parser.add_argument("--postgres-url", default="", help="Optional Postgres URL")
    parser.add_argument(
        "--laws-dir",
        default="data/raw/syrian_law_1920-2024_ar",
        help="Directory of raw Syrian laws",
    )
    parser.add_argument(
        "--marsoum-dir",
        default="data/raw/syrian_memory_marsoum",
        help="Directory of raw Marsoums",
    )
    parser.add_argument("--limit", type=int, default=0, help="Optional max laws to ingest (0 = all)")
    args = parser.parse_args(argv)

    if args.postgres_url:
        uow_factory = lambda: PostgresUnitOfWork(args.postgres_url)
    else:
        db_path = Path(args.sqlite_db)
        init_sqlite_database(db_path).close()
        uow_factory = lambda: SqliteUnitOfWork(db_path)

    # Collect & deduplicate by law_id (preferring .txt over .pdf over .jpg)
    ext_priority = {".txt": 0, ".pdf": 1, ".jpg": 2, ".jpeg": 2, ".png": 2}
    entries_by_id: dict[str, dict] = {}
    unparsed = 0

    for src_dir, tag in ((Path(args.laws_dir), "syrian_law_1920_2024"), (Path(args.marsoum_dir), "syrian_memory_marsoum")):
        if not src_dir.is_dir():
            continue
        for fpath in sorted(src_dir.rglob("*")):
            if not fpath.is_file() or fpath.name.startswith("."):
                continue
            parsed = _parse_file_entry(fpath, source_tag=tag)
            if parsed is None:
                unparsed += 1
                continue
            lid = parsed["law_id"]
            if lid not in entries_by_id:
                entries_by_id[lid] = parsed
            else:
                cur_prio = ext_priority.get(entries_by_id[lid]["file_path"].suffix.lower(), 9)
                new_prio = ext_priority.get(fpath.suffix.lower(), 9)
                if new_prio < cur_prio:
                    entries_by_id[lid] = parsed

    ordered_entries = list(entries_by_id.values())
    if args.limit > 0:
        ordered_entries = ordered_entries[: args.limit]

    central = ConsumerPrincipal(
        consumer_id="batch-ingestor",
        tier=ConsumerTier.CENTRAL_AUTHORITY,
        clearance=ClearanceLevel.SOVEREIGN_AUTHORITY,
        can_view_drafts=True,
    )
    cmd_service = LawCommandService(uow_factory)

    # Pre-fetch existing IDs for fast idempotency
    with uow_factory() as uow:
        existing_ids = {
            l.id.value for l in uow.laws.list_laws(include_drafts=True, limit=100_000)
        }

    ingested = 0
    skipped_existing = 0
    errors = 0
    now_utc = datetime.now(timezone.utc)

    for entry in ordered_entries:
        lid = entry["law_id"]
        if lid in existing_ids:
            skipped_existing += 1
            continue
        text_ar = _load_text_for_entry(entry)
        try:
            cmd_service.enact_law(
                EnactLawCommand(
                    law_id=lid,
                    law_number=entry["law_number"],
                    title_ar=entry["title_ar"],
                    year=entry["year"],
                    instrument_type=entry["instrument_type"],
                    issuing_authority=entry["issuing_authority"],
                    effective_from=entry["effective_from"],
                    initial_status=LawStatus.ACTIVE,
                    domains=("general",),
                    articles=(
                        DraftArticleInput(
                            article_number="1",
                            text_ar=text_ar,
                        ),
                    ),
                    reason=f"Batch ingest from {entry['source_tag']}",
                    occurred_at=now_utc,
                ),
                central,
            )
            ingested += 1
            existing_ids.add(lid)
        except Exception:
            errors += 1

    print(
        json.dumps(
            {
                "unique_laws_discovered": len(entries_by_id),
                "unparsed_filenames": unparsed,
                "ingested": ingested,
                "skipped_existing": skipped_existing,
                "errors": errors,
                "sqlite_db": args.sqlite_db if not args.postgres_url else None,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
