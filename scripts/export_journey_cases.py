#!/usr/bin/env python3
"""Export journey test cases to JSON for Playwright E2E."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from journey_validation import build_test_cases, case_to_export_dict

OUT = ROOT / "tests" / "fixtures" / "journey_cases.json"


def main() -> int:
    cases = build_test_cases()
    payload = {
        "version": 1,
        "count": len(cases),
        "cases": [case_to_export_dict(c) for c in cases],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(cases)} cases → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
