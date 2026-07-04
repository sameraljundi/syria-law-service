#!/usr/bin/env python3
"""Batch-translate SYRIA.LAW GA judgment principles (EN → legal Arabic).

Source: data/case_law_manifest.json (279 judgments from Case Law | SYRIA.LAW.pdf).
Writes `principle_ar` per judgment and sets translation_tier=machine.
Saves after each success so long runs can resume.

Usage:
  python scripts/translate_case_principles.py --all
  python scripts/translate_case_principles.py --subjects "Evidence Law,Arbitration Law"
  LLM_BASE_URL=http://localhost:11434/v1 python scripts/translate_case_principles.py --all
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data" / "case_law_manifest.json"

_SYSTEM = """You translate English legal principles from Syrian Court of Cassation General Assembly judgments into formal legal Arabic.

Rules:
- Preserve law numbers, article numbers, judgment numbers, and years exactly (Western digits: 359/1947, 14/1967).
- Use standard Syrian / civil-law Arabic terminology.
- Output ONLY the Arabic translation — no preamble, labels, or English.
- If the input is already Arabic, return it unchanged."""

_USER = """Translate this GA judgment principle to legal Arabic:

{principle}"""


def _split_chunks(text: str, max_len: int = 700) -> list[str]:
    text = text.strip()
    if len(text) <= max_len:
        return [text]
    parts = [p.strip() for p in re.split(r"\n+", text) if p.strip()]
    chunks: list[str] = []
    buf: list[str] = []
    size = 0
    for part in parts:
        if len(part) > max_len:
            if buf:
                chunks.append("\n".join(buf))
                buf, size = [], 0
            for i in range(0, len(part), max_len):
                chunks.append(part[i : i + max_len])
            continue
        if size + len(part) + 1 > max_len and buf:
            chunks.append("\n".join(buf))
            buf, size = [part], len(part)
        else:
            buf.append(part)
            size += len(part) + 1
    if buf:
        chunks.append("\n".join(buf))
    return chunks


def _chat(base_url: str, model: str, principle: str, timeout: float) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": _USER.format(principle=principle)},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    return content.strip()


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= c <= "\u06ff" for c in text)


def _translate_one(
    principle: str,
    *,
    base_url: str,
    model: str,
    timeout: float,
    retries: int,
) -> str:
    chunks = _split_chunks(principle)
    translated: list[str] = []
    for ci, chunk in enumerate(chunks, 1):
        last_err: Exception | None = None
        out = ""
        for attempt in range(retries + 1):
            try:
                out = _chat(base_url, model, chunk, timeout)
                if not out:
                    raise ValueError("empty translation")
                if not _has_arabic(out):
                    raise ValueError(f"no Arabic script in output: {out[:80]!r}")
                break
            except Exception as e:
                last_err = e
                if attempt < retries:
                    time.sleep(min(2 ** attempt, 8))
        else:
            raise RuntimeError(f"chunk {ci}/{len(chunks)} failed: {last_err}")
        translated.append(out)
    return "\n".join(translated)


def _save_manifest(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Translate case-law principles to Arabic")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--subjects", default="", help="Comma-separated subject_area filter")
    parser.add_argument("--all", action="store_true", help="Translate all judgments missing principle_ar")
    parser.add_argument("--force", action="store_true", help="Re-translate even if principle_ar exists")
    parser.add_argument("--dry-run", action="store_true", help="List targets without calling LLM")
    parser.add_argument("--limit", type=int, default=0, help="Max judgments to translate (0 = no cap)")
    parser.add_argument("--timeout", type=float, default=float(os.getenv("LLM_REQUEST_TIMEOUT", "420")))
    parser.add_argument("--shortest-first", action="store_true", default=True)
    parser.add_argument("--no-shortest-first", action="store_false", dest="shortest_first")
    args = parser.parse_args()

    if not args.all and not args.subjects.strip():
        parser.error("Specify --all or --subjects")

    base_url = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
    model = os.getenv("LLM_MODEL", "qwen2.5:7b")

    manifest_path = args.manifest
    if not manifest_path.exists():
        print(f"Manifest not found: {manifest_path}", file=sys.stderr)
        return 1

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    judgments = data.get("judgments") or []

    subject_filter: set[str] | None = None
    if args.subjects.strip():
        subject_filter = {s.strip() for s in args.subjects.split(",") if s.strip()}

    targets = []
    for j in judgments:
        if subject_filter and (j.get("subject_area") or "") not in subject_filter:
            continue
        principle = (j.get("principle") or "").strip()
        if not principle:
            continue
        existing = (j.get("principle_ar") or "").strip()
        if existing and not args.force:
            continue
        targets.append(j)

    if args.shortest_first:
        targets.sort(key=lambda j: len((j.get("principle") or "")))

    if args.limit > 0:
        targets = targets[: args.limit]

    already = sum(1 for j in judgments if (j.get("principle_ar") or "").strip())
    print(f">>> LLM: {model} @ {base_url}")
    print(f">>> Manifest: {len(judgments)} judgment(s), {already} already translated")
    print(f">>> Targets: {len(targets)} judgment(s)")

    if args.dry_run:
        for j in targets:
            n = len(j.get("principle") or "")
            print(f"  - {j.get('canonical_id')} ({j.get('subject_area')}, {n} chars)")
        return 0

    if not targets:
        print(">>> Nothing to translate.")
        return 0

    ok = 0
    failed: list[str] = []
    for i, j in enumerate(targets, 1):
        cid = j.get("canonical_id", "?")
        subject = j.get("subject_area", "")
        principle = (j.get("principle") or "").strip()
        print(f">>> [{i}/{len(targets)}] {cid} ({subject}, {len(principle)} chars) ...", flush=True)
        try:
            j["principle_ar"] = _translate_one(
                principle,
                base_url=base_url,
                model=model,
                timeout=args.timeout,
                retries=1,
            )
            j["translation_tier"] = "machine"
            ok += 1
            _save_manifest(manifest_path, data)
            print(f"    OK ({len(j['principle_ar'])} chars AR)", flush=True)
        except Exception as e:
            failed.append(cid)
            print(f"    FAILED: {e}", file=sys.stderr, flush=True)

    print(f">>> Done: {ok}/{len(targets)} translated, {len(failed)} failed")
    if failed:
        print(f">>> Failed IDs: {', '.join(failed[:20])}" + (" ..." if len(failed) > 20 else ""))
    return 0 if not failed else 2


if __name__ == "__main__":
    raise SystemExit(main())
