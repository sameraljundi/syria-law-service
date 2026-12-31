#!/usr/bin/env python3
"""Push laws from a local SQLite DB to a live National Law Service via POST /v1/admin/laws.

Usage:
  LAW_SERVICE_CENTRAL_API_KEY=... \\
  uv run --no-project --python 3.12 --with httpx \\
    python scripts/push_sqlite_laws_to_http.py \\
      --base-url http://localhost:8015 \\
      --sqlite-db data/national_law_service.sqlite
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

try:
    import httpx
except ImportError:  # pragma: no cover
    print("httpx required: pip install httpx", file=sys.stderr)
    raise SystemExit(2)


def _load_laws(db_path: Path, *, batch_style_only: bool) -> list[dict[str, Any]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    where = ""
    if batch_style_only:
        where = (
            "WHERE id LIKE 'LAW-%' OR id LIKE 'LEG-DECREE-%' OR id LIKE 'PRES-DEC-%'"
        )
    laws = conn.execute(f"SELECT * FROM laws {where} ORDER BY year, id").fetchall()
    out: list[dict[str, Any]] = []
    for law in laws:
        versions = conn.execute(
            """
            SELECT article_number, text_ar, text_en, title_ar, title_en, version
            FROM law_article_versions
            WHERE law_id = ? AND effective_to IS NULL
            ORDER BY CAST(article_number AS INTEGER), article_number, version
            """,
            (law["id"],),
        ).fetchall()
        # Prefer one version per article_number (latest version number)
        by_num: dict[str, sqlite3.Row] = {}
        for v in versions:
            prev = by_num.get(v["article_number"])
            if prev is None or int(v["version"]) >= int(prev["version"]):
                by_num[v["article_number"]] = v
        articles = []
        for num, v in sorted(by_num.items(), key=lambda kv: (len(kv[0]), kv[0])):
            art: dict[str, Any] = {
                "article_number": v["article_number"],
                "text_ar": v["text_ar"] or law["title_ar"],
            }
            if v["text_en"]:
                art["text_en"] = v["text_en"]
            if v["title_ar"]:
                art["title_ar"] = v["title_ar"]
            if v["title_en"]:
                art["title_en"] = v["title_en"]
            articles.append(art)
        if not articles:
            articles = [{"article_number": "1", "text_ar": law["title_ar"]}]

        domains = json.loads(law["domains_json"] or '["general"]')
        payload: dict[str, Any] = {
            "law_id": law["id"],
            "law_number": law["law_number"],
            "title_ar": law["title_ar"],
            "year": int(law["year"]),
            "instrument_type": law["instrument_type"],
            "issuing_authority": law["issuing_authority"],
            "effective_from": law["entry_into_force_date"],
            "initial_status": law["status"] if law["status"] != "modified" else "active",
            "domains": domains or ["general"],
            "clearance_level": int(law["clearance_level"] or 10),
            "articles": articles,
            "reason": "Batch seed from local national_law_service.sqlite",
        }
        if law["title_en"]:
            payload["title_en"] = law["title_en"]
        if law["summary_ar"]:
            payload["summary_ar"] = law["summary_ar"]
        if law["summary_en"]:
            payload["summary_en"] = law["summary_en"]
        out.append(payload)
    conn.close()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Push SQLite laws to HTTP admin API")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--sqlite-db", default="data/national_law_service.sqlite")
    parser.add_argument("--api-key", default=os.getenv("LAW_SERVICE_CENTRAL_API_KEY", ""))
    parser.add_argument("--batch-style-only", action="store_true", default=True)
    parser.add_argument("--include-all", action="store_true", help="Include demo / non-batch IDs")
    parser.add_argument("--sleep-ms", type=int, default=220, help="Delay between POSTs")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--progress-every", type=int, default=25)
    parser.add_argument(
        "--allow-lossy-legacy-push",
        action="store_true",
        help="Required override: this legacy script drops end dates, links, and source flags",
    )
    args = parser.parse_args(argv)

    if not args.allow_lossy_legacy_push:
        print(
            "REFUSED: push_sqlite_laws_to_http.py drops effective_to end dates, relations, and "
            "source flags. Use scripts/reconcile_import_to_postgres.py or data/published/ instead. "
            "Pass --allow-lossy-legacy-push only for throwaway local tests.",
            file=sys.stderr,
        )
        return 2

    if not args.api_key:
        print("LAW_SERVICE_CENTRAL_API_KEY (or --api-key) required", file=sys.stderr)
        return 2

    batch_style_only = not args.include_all
    laws = _load_laws(Path(args.sqlite_db), batch_style_only=batch_style_only)
    if args.limit > 0:
        laws = laws[: args.limit]

    base = args.base_url.rstrip("/")
    url = f"{base}/v1/admin/laws"
    headers = {
        "Content-Type": "application/json",
        "X-API-Key": args.api_key,
        "X-Correlation-ID": "batch-seed-sqlite",
    }

    created = 0
    skipped = 0
    errors = 0
    error_samples: list[dict[str, Any]] = []
    started = time.time()

    print(
        json.dumps(
            {
                "event": "start",
                "base_url": base,
                "laws_to_push": len(laws),
                "sqlite_db": args.sqlite_db,
            }
        ),
        flush=True,
    )

    with httpx.Client(timeout=60.0) as client:
        # Wake free-tier service
        try:
            client.get(f"{base}/health", timeout=30.0)
        except Exception as exc:
            print(json.dumps({"event": "wake_failed", "error": str(exc)}), flush=True)

        for i, payload in enumerate(laws, start=1):
            law_id = payload["law_id"]
            attempt = 0
            while True:
                attempt += 1
                try:
                    resp = client.post(url, headers=headers, json=payload)
                except Exception as exc:
                    if attempt < 5:
                        time.sleep(min(2**attempt, 20))
                        continue
                    errors += 1
                    if len(error_samples) < 20:
                        error_samples.append({"law_id": law_id, "error": str(exc)})
                    break

                if resp.status_code == 201:
                    created += 1
                    break
                if resp.status_code in (409, 422) and (
                    "already" in resp.text.lower()
                    or "exists" in resp.text.lower()
                    or "duplicate" in resp.text.lower()
                    or "LawAlreadyExists" in resp.text
                    or "already_exists" in resp.text.lower()
                ):
                    skipped += 1
                    break
                if resp.status_code == 409:
                    skipped += 1
                    break
                if resp.status_code == 429 or resp.status_code >= 500:
                    if attempt < 8:
                        retry_after = resp.headers.get("Retry-After")
                        delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2**attempt, 30)
                        time.sleep(delay)
                        continue
                errors += 1
                if len(error_samples) < 20:
                    error_samples.append(
                        {
                            "law_id": law_id,
                            "status": resp.status_code,
                            "body": resp.text[:300],
                        }
                    )
                break

            if i % args.progress_every == 0 or i == len(laws):
                elapsed = time.time() - started
                rate = i / elapsed if elapsed else 0
                print(
                    json.dumps(
                        {
                            "event": "progress",
                            "done": i,
                            "total": len(laws),
                            "created": created,
                            "skipped": skipped,
                            "errors": errors,
                            "elapsed_s": round(elapsed, 1),
                            "rate_per_s": round(rate, 2),
                        }
                    ),
                    flush=True,
                )

            if args.sleep_ms > 0:
                time.sleep(args.sleep_ms / 1000.0)

    summary = {
        "event": "done",
        "laws_to_push": len(laws),
        "created": created,
        "skipped": skipped,
        "errors": errors,
        "elapsed_s": round(time.time() - started, 1),
        "error_samples": error_samples,
        "base_url": base,
    }
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
