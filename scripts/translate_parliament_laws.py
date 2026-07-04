#!/usr/bin/env python3
"""Translate Arabic parliament PDFs to English article sidecars for ETL ingest.

Reads manifest files.ar → extracts Arabic articles → Ollama translation →
writes {pdf_stem}_en_translated.json beside the PDF (picked up by etl_pipeline).

Usage:
  # List matched laws needing translation
  python3 scripts/match_parliament_ar_to_manifest.py --syria-law-only

  # Dry-run one law
  python3 scripts/translate_parliament_laws.py --canonical-id SYR_LAW_25_2003_TAX_EVASION --dry-run

  # Translate SYRIA.LAW priority set (resume-safe)
  OLLAMA_MODEL=qwen3:14b python3 scripts/translate_parliament_laws.py --syria-law-only

  # Tax domain only, first 3 laws
  python3 scripts/translate_parliament_laws.py --domain tax --limit 3

After translation, re-ingest:
  docker compose --profile ingest run --rm ingestion \\
    python /app/ingestion/etl_pipeline.py --incremental
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ingestion"))
sys.path.insert(0, str(ROOT / "scripts"))

from law_text import (  # noqa: E402
    MIN_ARTICLES,
    chunk_by_article,
    chunk_fixed_size,
    en_translated_json_path,
    read_file,
    resolve_source,
)
from match_parliament_ar_to_manifest import SYRIA_LAW_CANONICAL_IDS  # noqa: E402

MANIFEST = ROOT / "data" / "legislation_master.json"
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
ALLOWED_MODELS = ("qwen3:14b", "llama3.1:8b", "qwen2.5:7b")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3:14b")

_SYSTEM = """You are a professional Syrian legal translator. Translate the given Arabic statutory article into formal English legal language.

Rules:
- Preserve article numbers and law references exactly (Western digits).
- Use standard Syrian / civil-law English terminology.
- Output ONLY the translated article text. No preamble, notes, or markdown fences.
- If the source begins with "المادة N:" keep the English form "Article N:" at the start.
"""


def _validate_model() -> None:
    if MODEL not in ALLOWED_MODELS:
        allowed = ", ".join(ALLOWED_MODELS)
        raise SystemExit(f"OLLAMA_MODEL must be one of: {allowed}. Got {MODEL!r}")


def _ollama_translate(article_ar: str, *, title_en: str = "") -> str:
    context = f"Law: {title_en}\n\n" if title_en else ""
    payload = {
        "model": MODEL,
        "prompt": f"{context}Translate this Arabic legal article to English:\n\n{article_ar}",
        "system": _SYSTEM,
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 4096},
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("response") or "").strip()


def _select_docs(
    docs: list[dict],
    *,
    canonical_ids: list[str],
    syria_law_only: bool,
    domain: str | None,
    limit: int,
    skip_existing: bool,
    force: bool,
) -> list[dict]:
    out: list[dict] = []
    for doc in docs:
        cid = doc.get("canonical_id")
        if canonical_ids and cid not in canonical_ids:
            continue
        if syria_law_only and cid not in SYRIA_LAW_CANONICAL_IDS:
            continue
        if domain and doc.get("domain") != domain:
            continue
        ar_rel = (doc.get("files") or {}).get("ar") or ""
        ar_abs = resolve_source(ar_rel.strip())
        if not ar_abs:
            continue
        sidecar = en_translated_json_path(ar_abs)
        if skip_existing and not force and Path(sidecar).is_file():
            continue
        out.append(doc)
        if limit and len(out) >= limit:
            break
    return out


def translate_document(doc: dict, *, dry_run: bool = False) -> int:
    cid = doc["canonical_id"]
    ar_rel = (doc.get("files") or {}).get("ar") or ""
    ar_abs = resolve_source(ar_rel.strip())
    if not ar_abs:
        print(f"[SKIP] {cid}: AR file not found ({ar_rel})")
        return 0

    sidecar = en_translated_json_path(ar_abs)
    title_en = doc.get("title_en") or doc.get("title_ar") or cid

    text_ar = read_file(ar_abs)
    if not text_ar.strip():
        print(f"[SKIP] {cid}: empty Arabic text from {ar_abs}")
        return 0

    chunks_ar = chunk_by_article(text_ar, "ar")
    method = "article"
    if len(chunks_ar) < MIN_ARTICLES:
        chunks_ar = chunk_fixed_size(text_ar)
        method = "fixed"

    print(f"[{cid}] {title_en}")
    print(f"  AR: {ar_rel}  |  chunks: {len(chunks_ar)} ({method})  |  sidecar: {sidecar}")

    if dry_run:
        return len(chunks_ar)

    existing: dict[str, str] = {}
    if Path(sidecar).is_file():
        try:
            existing = json.loads(Path(sidecar).read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}

    translated = dict(existing)
    pending = [k for k in sorted(chunks_ar.keys(), key=lambda x: int(x) if str(x).isdigit() else 9999) if k not in translated]
    print(f"  Translating {len(pending)} / {len(chunks_ar)} chunks (model={MODEL})...")

    for i, key in enumerate(pending, 1):
        ar_text = chunks_ar[key]
        try:
            en_text = _ollama_translate(ar_text, title_en=title_en)
            translated[key] = en_text
            Path(sidecar).write_text(
                json.dumps(translated, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"    [{i}/{len(pending)}] article {key} OK ({len(en_text)} chars)")
        except (urllib.error.URLError, TimeoutError, KeyError) as exc:
            print(f"    [FAIL] article {key}: {exc}")
            break
        time.sleep(0.2)

    print(f"  Saved {len(translated)} translations → {sidecar}")
    return len(translated)


def main() -> int:
    _validate_model()
    parser = argparse.ArgumentParser(description="Translate parliament AR PDFs to EN sidecar JSON")
    parser.add_argument("--canonical-id", action="append", dest="canonical_ids", default=[])
    parser.add_argument("--syria-law-only", action="store_true", help="Only SYRIA.LAW priority canonical IDs")
    parser.add_argument("--domain", help="Filter manifest domain (e.g. tax, investment)")
    parser.add_argument("--limit", type=int, default=0, help="Max documents to process (0=all)")
    parser.add_argument("--dry-run", action="store_true", help="Show chunk counts only, no LLM calls")
    parser.add_argument("--force", action="store_true", help="Re-translate even if sidecar exists")
    parser.add_argument("--no-skip-existing", action="store_true", help="Include docs that already have sidecars")
    args = parser.parse_args()

    with open(MANIFEST, encoding="utf-8") as f:
        docs = json.load(f)["documents"]

    selected = _select_docs(
        docs,
        canonical_ids=args.canonical_ids,
        syria_law_only=args.syria_law_only,
        domain=args.domain,
        limit=args.limit,
        skip_existing=not args.no_skip_existing,
        force=args.force,
    )

    if not selected:
        print("No documents selected. Run match_parliament_ar_to_manifest.py first.")
        return 1

    print(f"Selected {len(selected)} document(s)  |  Ollama: {OLLAMA_URL}  |  model: {MODEL}\n")
    total = 0
    for doc in selected:
        total += translate_document(doc, dry_run=args.dry_run)
        print()

    print(f"Done. Chunks translated: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
