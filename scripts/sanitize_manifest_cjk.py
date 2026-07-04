#!/usr/bin/env python3
"""Strip CJK contamination and website footers from manifest text fields.

Removes:
  - Chinese/Japanese/Korean bleed from bad translation models
  - Syrian Parliament site chrome (terms, privacy, captcha, view counts)

Usage:
  python3 scripts/sanitize_manifest_cjk.py
  python3 scripts/sanitize_manifest_cjk.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from tools.text_clean import CJK_RE, clean_display_text  # noqa: E402

DEFAULT_PATHS = [
    ROOT / "data" / "legislation_master.json",
    ROOT / "data" / "business_guides_master.json",
    ROOT / "data" / "case_law_manifest.json",
]

# Summaries that only describe the website chrome (not law text)
_BOILERPLATE_SUMMARY_RE = re.compile(
    r"(?i)("
    r"ليس قانون|ليست مادة قانونية|ليس قانونيا|لا يحتوي على أي مادة|"
    r"رابط للموقع|صفحة عنوان|رأسية لصفحة|معلومات عامة حول الموقع|"
    r"تعليمات للكود|رمز التحقق|حقوق الطبع والنشر لمجلس الشعب|"
    r"شروط استخدام الخصوصية والتواصل|"
    r"شروط الاستخدام والخصوصية|"
    r"طريقة الاتصال بالمجلس|طرق التواصل مع|"
    r"الموقع الرسمي لمجلس الشعب"
    r")"
)


def _cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    return len(CJK_RE.findall(text)) / max(len(text), 1)


def sanitize_string(text: str) -> str:
    if not text or not isinstance(text, str):
        return text
    cleaned = clean_display_text(text)
    # Drop article summaries that only narrate website chrome
    if _BOILERPLATE_SUMMARY_RE.search(cleaned) and len(cleaned) < 220:
        return ""
    return cleaned


def sanitize_keywords(items: list) -> list:
    out = []
    for item in items:
        if not isinstance(item, str):
            continue
        if CJK_RE.search(item) or _cjk_ratio(item) >= 0.2:
            continue
        cleaned = sanitize_string(item)
        if cleaned:
            out.append(cleaned)
    return out

def sanitize_obj(obj: Any) -> tuple[Any, int]:
    """Return (sanitized, changes_count)."""
    changes = 0
    if isinstance(obj, dict):
        new = {}
        for k, v in obj.items():
            if k in ("keywords", "keywords_ar", "keywords_en") and isinstance(v, list):
                cleaned = sanitize_keywords(v)
                if cleaned != v:
                    changes += abs(len(v) - len(cleaned)) or 1
                new[k] = cleaned
            else:
                nv, c = sanitize_obj(v)
                changes += c
                new[k] = nv
        return new, changes
    if isinstance(obj, list):
        new_list = []
        for item in obj:
            nv, c = sanitize_obj(item)
            changes += c
            new_list.append(nv)
        return new_list, changes
    if isinstance(obj, str):
        cleaned = sanitize_string(obj)
        if cleaned != obj:
            return cleaned, 1
        return obj, 0
    return obj, 0


def process_file(path: Path, *, dry_run: bool) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    cleaned, changes = sanitize_obj(data)
    report = {"path": str(path), "changes": changes, "written": False}
    if changes and not dry_run:
        backup = path.with_suffix(path.suffix + ".pre_cjk_sanitize.bak")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        report["written"] = True
        report["backup"] = str(backup)
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--paths", nargs="*", type=Path, default=DEFAULT_PATHS)
    args = ap.parse_args()

    for path in args.paths:
        path = path if path.is_absolute() else ROOT / path
        if not path.is_file():
            print(f"SKIP missing {path}")
            continue
        report = process_file(path, dry_run=args.dry_run)
        action = "DRY" if args.dry_run else ("WROTE" if report["written"] else "CLEAN")
        print(f"{action} changes={report['changes']} {report['path']}")
        if report.get("backup"):
            print(f"  backup → {report['backup']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
