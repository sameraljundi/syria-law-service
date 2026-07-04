#!/usr/bin/env python3
"""Extract Arabic GA principles from السوابق القضائية PDF → case_law_manifest.json.

The PDF mixes Arabic blocks (حكم المحكمة رقم N/YYYY) with later English
Google-Translate pages. Only the Arabic sections are imported as principle_ar.

Usage:
  python scripts/parse_arabic_case_law_pdf.py
  python scripts/parse_arabic_case_law_pdf.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PDF = ROOT / "data" / "syria_law" / "case_law" / "السوابق القضائية _ القانون السوري.pdf"
DEFAULT_MANIFEST = ROOT / "data" / "case_law_manifest.json"

HEADER_RE = re.compile(
    r"(?:^|\n)\s*(?:([\u0600-\u06FF\s]+?)\s*\n\s*)?(\d{1,4}/\d{4})\s+رقم\s+المحكمة\s+حكم\s*\n",
    re.M,
)
_NOISE_RE = re.compile(r"6/\d{2}/\d{2}|https?://|translate\.goog", re.I)

_AR_SUBJECT_MAP = {
    "القانون الدستوري": "Constitutional Law",
    "الدستوري القانون": "Constitutional Law",
    "المدنية الإجراءات": "Civil Procedure",
    "الإجراءات المدنية": "Civil Procedure",
    "المدنية اإلجراءات": "Civil Procedure",
    "البينات": "Evidence Law",
    "قانون البينات": "Evidence Law",
    "التحكيم": "Arbitration Law",
    "العقار": "Property Law",
    "العقاري القانون": "Property Law",
    "التجاري القانون": "Commercial Law",
    "الجزائي القانون": "Criminal Law",
    "الجزائية الإجراءات": "Criminal Procedure",
    "الأحوال الشخصية": "Family Law",
    "العقود": "Contract Law",
    "البحرية": "Maritime Law",
    "الشركات": "Company Law",
    "العمل": "Employment Law",
}


def _fix_rtl_line(line: str) -> str:
    line = line.strip()
    if not line or not any("\u0600" <= c <= "\u06ff" for c in line):
        return line
    return " ".join(reversed(line.split()))


def _fix_rtl_text(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith(".") and len(line) > 1 and any("\u0600" <= c <= "\u06ff" for c in line):
            line = _fix_rtl_line(line[1:]) + "."
        else:
            line = _fix_rtl_line(line)
        lines.append(line)
    return "\n".join(lines)


def _normalize_subject(raw: str) -> str:
    fixed = _fix_rtl_line(raw.strip())
    return _AR_SUBJECT_MAP.get(fixed, _AR_SUBJECT_MAP.get(raw.strip(), fixed))


def extract_arabic_principles(pdf_path: Path) -> dict[str, dict]:
    try:
        import fitz
    except ImportError as exc:
        raise SystemExit("PyMuPDF required: pip install PyMuPDF") from exc

    text = "\n".join(page.get_text() for page in fitz.open(pdf_path))
    headers = list(HEADER_RE.finditer(text))
    out: dict[str, dict] = {}

    for i, m in enumerate(headers):
        num = m.group(2)
        subject_raw = (m.group(1) or "").strip()
        start = m.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        body = text[start:end].strip()
        body = _NOISE_RE.split(body)[0].strip()
        body = re.sub(r"\n{3,}", "\n\n", body)
        principle_ar = _fix_rtl_text(body)
        if not principle_ar or len(principle_ar) < 20:
            continue
        out[num] = {
            "judgment_number": num,
            "subject_area_ar": _normalize_subject(subject_raw) if subject_raw else "",
            "principle_ar": principle_ar,
        }
    return out


def merge_into_manifest(
    manifest_path: Path,
    extracted: dict[str, dict],
    *,
    dry_run: bool = False,
) -> tuple[int, int, list[str]]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    judgments = data.get("judgments") or []
    merged = 0
    conflicts: list[str] = []

    for j in judgments:
        num = j.get("judgment_number", "")
        block = extracted.get(num)
        if not block:
            continue
        existing = (j.get("principle_ar") or "").strip()
        if existing and existing != block["principle_ar"]:
            conflicts.append(num)
        j["principle_ar"] = block["principle_ar"]
        j["translation_tier"] = "official"
        j["principle_ar_source"] = "السوابق القضائية _ القانون السوري.pdf"
        merged += 1

    if not dry_run:
        manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return merged, len(judgments), conflicts


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Arabic principles from case-law PDF")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--export", type=Path, help="Write extracted JSON for review")
    args = parser.parse_args()

    if not args.pdf.exists():
        print(f"PDF not found: {args.pdf}", file=sys.stderr)
        return 1

    extracted = extract_arabic_principles(args.pdf)
    print(f">>> Extracted {len(extracted)} Arabic judgment(s) from {args.pdf.name}")

    if args.export:
        args.export.write_text(
            json.dumps(list(extracted.values()), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f">>> Exported to {args.export}")

    merged, total, conflicts = merge_into_manifest(args.manifest, extracted, dry_run=args.dry_run)
    print(f">>> Merged {merged} / {total} manifest judgment(s)")
    if conflicts:
        print(f">>> Overwrote {len(conflicts)} existing principle_ar value(s)")
    remaining = total - merged
    if remaining:
        print(f">>> {remaining} judgment(s) still English-only (not in Arabic PDF sections)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
